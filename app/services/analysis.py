import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from app.config import (
    ANALYSIS_FPS,
    MAX_ANALYSIS_HEIGHT,
    MAX_ANALYSIS_WIDTH,
    MIN_VIOLATION_DURATION_SEC,
    OUTPUT_DIR,
    PPE_SMOOTH_WINDOW,
    REID_GAP_CLOSE_SEC,
    REID_HIST_THRESHOLD,
    REID_MAX_AGE,
    TRACKER_MAX_AGE,
    TRACKER_MIN_IOU,
    VIOLATION_TOLERANCE_SEC,
    ZONE_TOLERANCE_SEC,
)
from app.database.db import SessionLocal
from app.database.models import Analysis, Video, Violation
from app.detection.detector import Detector, associate_ppe
from app.services.video import compute_analysis_resolution
from app.tracking.tracker import SimpleTracker

detector_instance = None


def get_detector():
    global detector_instance
    if detector_instance is None:
        detector_instance = Detector()
    return detector_instance


class ViolationTracker:
    def __init__(self, track_id, tolerance, zone_tolerance, min_duration):
        self.track_id = track_id
        self.tolerance = tolerance
        self.zone_tolerance = zone_tolerance
        self.min_duration = min_duration

        self.helmet = {"on": False, "start": None, "last_missing": None}
        self.vest = {"on": False, "start": None, "last_missing": None}
        self.zone = {"in": False, "entry": None, "last_inside": None}

        self.helmet_segments = []
        self.vest_segments = []
        self.zone_segments = []

    def update_ppe(self, has_item, current_time, state, segments):
        if not has_item:
            if not state["on"]:
                state["on"] = True
                state["start"] = current_time
            state["last_missing"] = current_time
        elif state["on"] and state["last_missing"] is not None:
            if current_time - state["last_missing"] > self.tolerance:
                self.save_segment(segments, state["start"], state["last_missing"])
                state["on"] = False
                state["start"] = None

    def update_helmet(self, has_helmet, current_time):
        self.update_ppe(has_helmet, current_time, self.helmet, self.helmet_segments)

    def update_vest(self, has_vest, current_time):
        self.update_ppe(has_vest, current_time, self.vest, self.vest_segments)

    def update_zone(self, in_zone, current_time, time_limit):
        if in_zone:
            if self.zone["entry"] is None:
                self.zone["entry"] = current_time
                self.zone["in"] = True
            self.zone["last_inside"] = current_time
        elif self.zone["in"] and self.zone["last_inside"] is not None:
            if current_time - self.zone["last_inside"] > self.zone_tolerance:
                duration = self.zone["last_inside"] - self.zone["entry"]
                if duration > time_limit:
                    self.zone_segments.append((self.zone["entry"], self.zone["last_inside"]))
                self.zone["in"] = False
                self.zone["entry"] = None

    def save_segment(self, segments, start, end):
        if start is None or end is None:
            return
        if end - start >= self.min_duration:
            segments.append((start, end))

    def close_open(self, end_time, zone_limit):
        if self.helmet["on"]:
            self.save_segment(
                self.helmet_segments,
                self.helmet["start"],
                self.helmet["last_missing"] or end_time,
            )
            self.helmet = {"on": False, "start": None, "last_missing": None}

        if self.vest["on"]:
            self.save_segment(
                self.vest_segments,
                self.vest["start"],
                self.vest["last_missing"] or end_time,
            )
            self.vest = {"on": False, "start": None, "last_missing": None}

        if self.zone["in"]:
            duration = (self.zone["last_inside"] or end_time) - self.zone["entry"]
            if duration > zone_limit:
                self.zone_segments.append((self.zone["entry"], self.zone["last_inside"] or end_time))
            self.zone = {"in": False, "entry": None, "last_inside": None}


def person_in_zones(box, zones):
    x1, y1, x2, y2 = box[:4]
    center_x = (x1 + x2) / 2
    height = y2 - y1

    test_points = [
        (center_x, y2),
        (center_x, y1 + height * 0.85),
        (center_x, y1 + height * 0.5),
        (center_x, y1 + height * 0.15),
        (x1, y2),
        (x2, y2),
    ]

    for zone in zones:
        polygon = np.array(zone, dtype=np.float32)
        for point in test_points:
            if cv2.pointPolygonTest(polygon, point, False) >= 0:
                return True
    return False


def draw_annotations(frame, tracked, ppe_map, zones, violation_trackers, analysis):
    output = frame.copy()

    for zone in zones:
        points = np.array(zone, dtype=np.int32)
        overlay = output.copy()
        cv2.fillPoly(overlay, [points], (0, 0, 255))
        cv2.addWeighted(overlay, 0.2, output, 0.8, 0, output)
        cv2.polylines(output, [points], True, (0, 0, 255), 2)

    for i, tracked_box in enumerate(tracked):
        x1, y1, x2, y2, track_id = (
            int(tracked_box[0]),
            int(tracked_box[1]),
            int(tracked_box[2]),
            int(tracked_box[3]),
            int(tracked_box[4]),
        )
        ppe = ppe_map.get(i, {"has_helmet": False, "has_vest": False})
        vtracker = violation_trackers.get(track_id)

        has_violation = vtracker is not None and (
            (analysis.check_helmet and vtracker.helmet["on"])
            or (analysis.check_vest and vtracker.vest["on"])
            or (analysis.check_zone and vtracker.zone["in"])
        )
        color = (0, 0, 255) if has_violation else (0, 255, 0)
        cv2.rectangle(output, (x1, y1), (x2, y2), color, 2)

        label = f"ID:{track_id}"
        if analysis.check_helmet:
            label += " S+" if ppe["has_helmet"] else " S-"
        if analysis.check_vest:
            label += " L+" if ppe["has_vest"] else " L-"

        (text_width, text_height), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(output, (x1, y1 - text_height - 6), (x1 + text_width + 4, y1), color, -1)
        cv2.putText(
            output,
            label,
            (x1 + 2, y1 - 4),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
        )
    return output


def smooth_ppe(history, raw_ppe, window):
    history.append(raw_ppe)
    if len(history) > window:
        del history[:-window]

    count = len(history)
    helmet_votes = sum(1 for p in history if p["has_helmet"])
    vest_votes = sum(1 for p in history if p["has_vest"])
    return {
        "has_helmet": helmet_votes > count / 2,
        "has_vest": vest_votes > count / 2,
    }


def convert_to_h264(input_path, output_path):
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                input_path,
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "28",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                output_path,
            ],
            capture_output=True,
            timeout=300,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as error:
        print(f"[Analysis] H.264 konvertavimas nepavyko: {error}")
        return

    if result.returncode != 0 or not Path(output_path).exists():
        print("[Analysis] H.264 konvertavimas nepavyko, paliekamas pradinis įrašas")
        Path(output_path).unlink(missing_ok=True)
        return

    Path(input_path).unlink(missing_ok=True)
    Path(output_path).rename(input_path)


def open_gpu_reader(filepath):
    if not hasattr(cv2, "cudacodec") or cv2.cuda.getCudaEnabledDeviceCount() == 0:
        print("[Analysis] Vaizdo skaitymas: CPU (cudacodec neprieinamas)")
        return None
    try:
        reader = cv2.cudacodec.createVideoReader(filepath)
        print("[Analysis] Vaizdo skaitymas: GPU (cudacodec)")
        return reader
    except Exception as error:
        print(f"[Analysis] Vaizdo skaitymas: CPU (GPU nepavyko: {error})")
        return None


def read_frame(gpu_reader, video_capture, is_analysis_frame, has_writer):
    if gpu_reader is not None:
        ok, gpu_frame = gpu_reader.nextFrame()
        if not ok:
            return "end", None
        if not is_analysis_frame and not has_writer:
            return "skip", None
        frame = gpu_frame.download()
        if frame.ndim == 3 and frame.shape[2] == 4:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
        return "frame", frame

    if not is_analysis_frame and not has_writer:
        if not video_capture.grab():
            return "end", None
        return "skip", None

    ok, frame = video_capture.read()
    if not ok:
        return "end", None
    return "frame", frame


def save_violations(db, analysis_id, violation_trackers):
    helmet_count = vest_count = zone_count = 0

    for vtracker in violation_trackers.values():
        for start, end in vtracker.helmet_segments:
            db.add(
                Violation(
                    analysis_id=analysis_id,
                    violation_type="helmet",
                    track_id=vtracker.track_id,
                    start_time_sec=round(start, 2),
                    end_time_sec=round(end, 2),
                    duration_sec=round(end - start, 2),
                    description=f"Darbuotojas #{vtracker.track_id} be šalmo",
                )
            )
            helmet_count += 1

        for start, end in vtracker.vest_segments:
            db.add(
                Violation(
                    analysis_id=analysis_id,
                    violation_type="vest",
                    track_id=vtracker.track_id,
                    start_time_sec=round(start, 2),
                    end_time_sec=round(end, 2),
                    duration_sec=round(end - start, 2),
                    description=f"Darbuotojas #{vtracker.track_id} be liemenės",
                )
            )
            vest_count += 1

        for start, end in vtracker.zone_segments:
            duration = round(end - start, 2)
            db.add(
                Violation(
                    analysis_id=analysis_id,
                    violation_type="zone",
                    track_id=vtracker.track_id,
                    start_time_sec=round(start, 2),
                    end_time_sec=round(end, 2),
                    duration_sec=duration,
                    description=f"Darbuotojas #{vtracker.track_id} pavojingoje zonoje {duration}s",
                )
            )
            zone_count += 1

    return helmet_count, vest_count, zone_count


def run_analysis(analysis_id):
    db = SessionLocal()
    analysis = None
    try:
        analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            return

        video = db.query(Video).filter(Video.id == analysis.video_id).first()
        if not video:
            analysis.status = "failed"
            analysis.error_message = "Vaizdo įrašas nerastas"
            db.commit()
            return

        analysis.status = "processing"
        analysis.status_message = "Kraunami modeliai"
        analysis.started_at = datetime.now(timezone.utc)
        db.commit()

        detector = get_detector()

        gpu_reader = open_gpu_reader(video.filepath)
        video_capture = cv2.VideoCapture(video.filepath)
        if not video_capture.isOpened():
            analysis.status = "failed"
            analysis.error_message = "Nepavyko atidaryti vaizdo įrašo"
            db.commit()
            return

        original_fps = video_capture.get(cv2.CAP_PROP_FPS) or 25
        total_frames = int(video_capture.get(cv2.CAP_PROP_FRAME_COUNT))
        original_width = int(video_capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        original_height = int(video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT))

        analysis_fps = min(ANALYSIS_FPS, original_fps)
        frame_skip = max(1, int(round(original_fps / analysis_fps)))
        actual_fps = original_fps / frame_skip

        analysis_width, analysis_height = compute_analysis_resolution(
            original_width, original_height, MAX_ANALYSIS_WIDTH, MAX_ANALYSIS_HEIGHT
        )
        analysis.analysis_fps = actual_fps
        analysis.analysis_width = analysis_width
        analysis.analysis_height = analysis_height
        analysis.status_message = "Vykdoma analizė"
        db.commit()

        zones_raw = json.loads(analysis.zones_json) if analysis.zones_json else []
        if zones_raw and (analysis_width != original_width or analysis_height != original_height):
            scale_x = analysis_width / original_width
            scale_y = analysis_height / original_height
            zones = [[(int(x * scale_x), int(y * scale_y)) for x, y in zone] for zone in zones_raw]
        else:
            zones = zones_raw

        tracker = SimpleTracker(
            max_age=TRACKER_MAX_AGE,
            min_iou=TRACKER_MIN_IOU,
            reid_max_age=REID_MAX_AGE,
            reid_threshold=REID_HIST_THRESHOLD,
        )
        violation_trackers = {}
        last_seen_time = {}

        writer = None
        annotated_path = None
        if analysis.save_annotated:
            annotated_path = str(OUTPUT_DIR / f"annotated_{analysis_id}.mp4")
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(annotated_path, fourcc, original_fps, (analysis_width, analysis_height))
            analysis.annotated_video_path = annotated_path
            db.commit()

        start_time = time.time()
        frame_index = 0
        processed = 0
        last_tracked = []
        last_ppe_map = {}
        ppe_history = {}

        while True:
            is_analysis_frame = frame_index % frame_skip == 0
            status, frame = read_frame(gpu_reader, video_capture, is_analysis_frame, writer is not None)
            if status == "end":
                break
            if status == "skip":
                frame_index += 1
                continue

            current_time = frame_index / original_fps

            if analysis_width != original_width or analysis_height != original_height:
                frame = cv2.resize(frame, (analysis_width, analysis_height))

            if is_analysis_frame:
                persons, helmets, no_helmets, vests = detector.detect(frame)
                tracked = tracker.update(persons, frame)

                ppe_map = {}
                if analysis.check_helmet or analysis.check_vest:
                    raw_ppe = associate_ppe(tracked, helmets, no_helmets, vests)
                    for i, tracked_box in enumerate(tracked):
                        track_id = int(tracked_box[4])
                        raw = raw_ppe.get(i, {"has_helmet": False, "has_vest": False})
                        history = ppe_history.setdefault(track_id, [])
                        ppe_map[i] = smooth_ppe(history, raw, PPE_SMOOTH_WINDOW)

                for i, tracked_box in enumerate(tracked):
                    track_id = int(tracked_box[4])
                    if track_id not in violation_trackers:
                        violation_trackers[track_id] = ViolationTracker(
                            track_id,
                            VIOLATION_TOLERANCE_SEC,
                            ZONE_TOLERANCE_SEC,
                            MIN_VIOLATION_DURATION_SEC,
                        )
                    vtracker = violation_trackers[track_id]

                    previous_time = last_seen_time.get(track_id)
                    if previous_time is not None and (current_time - previous_time > REID_GAP_CLOSE_SEC):
                        vtracker.close_open(previous_time, analysis.zone_time_limit_sec)
                    last_seen_time[track_id] = current_time

                    ppe = ppe_map.get(i, {"has_helmet": False, "has_vest": False})

                    if analysis.check_helmet:
                        vtracker.update_helmet(ppe["has_helmet"], current_time)
                    if analysis.check_vest:
                        vtracker.update_vest(ppe["has_vest"], current_time)
                    if analysis.check_zone and zones:
                        vtracker.update_zone(
                            person_in_zones(tracked_box, zones),
                            current_time,
                            analysis.zone_time_limit_sec,
                        )

                last_tracked = tracked
                last_ppe_map = ppe_map

                processed += 1
                if processed % 10 == 0:
                    analysis.progress = min(99, (frame_index / max(total_frames, 1)) * 100)
                    db.commit()

            if writer:
                annotated = draw_annotations(frame, last_tracked, last_ppe_map, zones, violation_trackers, analysis)
                writer.write(annotated)

            frame_index += 1

        video_capture.release()

        if writer:
            writer.release()
            analysis.status_message = "Konvertuojamas anotuotas vaizdo įrašas"
            db.commit()
            h264_path = str(OUTPUT_DIR / f"annotated_{analysis_id}_h264.mp4")
            convert_to_h264(annotated_path, h264_path)

        video_duration = total_frames / original_fps if original_fps > 0 else 0
        for vtracker in violation_trackers.values():
            vtracker.close_open(video_duration, analysis.zone_time_limit_sec)

        analysis.status_message = "Saugomi rezultatai"
        db.commit()
        helmet_count, vest_count, zone_count = save_violations(db, analysis_id, violation_trackers)

        analysis.helmet_violations = helmet_count
        analysis.vest_violations = vest_count
        analysis.zone_violations = zone_count
        analysis.total_violations = helmet_count + vest_count + zone_count
        analysis.progress = 100
        analysis.status = "completed"
        analysis.status_message = "Baigta"
        analysis.completed_at = datetime.now(timezone.utc)
        analysis.analysis_duration_sec = round(time.time() - start_time, 1)
        db.commit()

    except Exception as error:
        if analysis is not None:
            try:
                analysis.status = "failed"
                analysis.error_message = str(error)[:500]
                analysis.completed_at = datetime.now(timezone.utc)
                db.commit()
            except Exception as commit_error:
                print(f"[Analysis] Nepavyko įrašyti klaidos būsenos: {commit_error}")
    finally:
        db.close()
