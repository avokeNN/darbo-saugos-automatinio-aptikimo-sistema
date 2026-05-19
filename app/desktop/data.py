import json
import shutil
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.config import OUTPUT_DIR, UPLOAD_DIR
from app.database.db import SessionLocal, init_db
from app.database.models import Analysis, Video, Violation
from app.services.analysis import run_analysis
from app.services.video import extract_first_frame, get_video_info

ALLOWED_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


@dataclass(slots=True)
class VideoRecord:
    id: int
    original_name: str
    filepath: str
    width: int
    height: int
    fps: float
    duration_sec: float
    first_frame_path: str | None


def import_video(source_path):
    init_db()

    source = Path(source_path)
    ext = source.suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Netinkamas failo formatas. Palaikomi: mp4, avi, mov, mkv, webm")

    new_filename = f"{uuid.uuid4().hex}{ext}"
    target = UPLOAD_DIR / new_filename
    shutil.copy2(source, target)

    info = get_video_info(target)
    if info is None:
        target.unlink(missing_ok=True)
        raise ValueError("Nepavyko nuskaityti vaizdo iraso")

    frame_path = OUTPUT_DIR / f"{uuid.uuid4().hex}.jpg"
    extract_first_frame(target, frame_path)

    db = SessionLocal()
    try:
        video = Video(
            filename=new_filename,
            original_name=source.name,
            filepath=str(target),
            width=info["width"],
            height=info["height"],
            fps=info["fps"],
            duration_sec=info["duration_sec"],
            frame_count=info["frame_count"],
            first_frame_path=str(frame_path),
        )
        db.add(video)
        db.commit()
        db.refresh(video)

        return VideoRecord(
            id=video.id,
            original_name=video.original_name,
            filepath=video.filepath,
            width=video.width or 0,
            height=video.height or 0,
            fps=video.fps or 0,
            duration_sec=video.duration_sec or 0,
            first_frame_path=video.first_frame_path,
        )
    finally:
        db.close()


def start_analysis_record(*, video_id, check_helmet, check_vest, check_zone, zone_time_limit, save_annotated, zones):
    init_db()

    if not (check_helmet or check_vest or check_zone):
        raise ValueError("Pasirinkite bent vieną tikrinimą")
    if check_zone and not zones:
        raise ValueError("Pažymėkite bent vieną pavojingą zoną")

    db = SessionLocal()
    try:
        video = db.query(Video).filter(Video.id == video_id).first()
        if not video:
            raise ValueError("Vaizdo įrašas nerastas")

        analysis = Analysis(
            video_id=video_id,
            check_helmet=check_helmet,
            check_vest=check_vest,
            check_zone=check_zone,
            zone_time_limit_sec=max(1, min(180, zone_time_limit)),
            save_annotated=save_annotated,
            zones_json=json.dumps(zones),
        )
        db.add(analysis)
        db.commit()
        db.refresh(analysis)
        analysis_id = int(analysis.id)
    finally:
        db.close()

    threading.Thread(target=run_analysis, args=(analysis_id,), daemon=True).start()
    return analysis_id


def get_analysis_status(analysis_id):
    db = SessionLocal()
    try:
        analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            raise ValueError("Analizė nerasta")
        return {
            "status": analysis.status,
            "progress": analysis.progress or 0,
            "status_message": analysis.status_message or "",
            "error_message": analysis.error_message or "",
        }
    finally:
        db.close()


def get_analysis_details(analysis_id):
    db = SessionLocal()
    try:
        analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            raise ValueError("Analizė nerasta")

        video = db.query(Video).filter(Video.id == analysis.video_id).first()
        violations = (
            db.query(Violation).filter(Violation.analysis_id == analysis_id).order_by(Violation.start_time_sec).all()
        )

        video_data = None
        if video:
            video_data = {
                "id": video.id,
                "original_name": video.original_name,
                "filepath": video.filepath,
                "duration_sec": video.duration_sec or 0,
                "width": video.width or 0,
                "height": video.height or 0,
                "fps": video.fps or 0,
                "first_frame_path": video.first_frame_path,
            }

        return {
            "id": analysis.id,
            "status": analysis.status,
            "progress": analysis.progress or 0,
            "status_message": analysis.status_message or "",
            "error_message": analysis.error_message or "",
            "video": video_data,
            "check_helmet": bool(analysis.check_helmet),
            "check_vest": bool(analysis.check_vest),
            "check_zone": bool(analysis.check_zone),
            "zone_time_limit_sec": analysis.zone_time_limit_sec or 2,
            "total_violations": analysis.total_violations or 0,
            "helmet_violations": analysis.helmet_violations or 0,
            "vest_violations": analysis.vest_violations or 0,
            "zone_violations": analysis.zone_violations or 0,
            "analysis_duration_sec": analysis.analysis_duration_sec,
            "analysis_fps": analysis.analysis_fps,
            "annotated_video_path": analysis.annotated_video_path,
            "violations": [
                {
                    "id": v.id,
                    "type": v.violation_type,
                    "track_id": v.track_id,
                    "start_time_sec": v.start_time_sec,
                    "end_time_sec": v.end_time_sec,
                    "duration_sec": v.duration_sec,
                    "description": v.description or "",
                }
                for v in violations
            ],
            "created_at": analysis.created_at,
            "started_at": analysis.started_at,
            "completed_at": analysis.completed_at,
        }
    finally:
        db.close()


def list_analyses():
    db = SessionLocal()
    try:
        analyses = db.query(Analysis).order_by(Analysis.created_at.desc()).all()

        video_ids = [a.video_id for a in analyses]
        videos = {v.id: v for v in db.query(Video).filter(Video.id.in_(video_ids)).all()} if video_ids else {}

        rows = []
        for a in analyses:
            video = videos.get(a.video_id)
            checks = []
            if a.check_helmet:
                checks.append("Šalmas")
            if a.check_vest:
                checks.append("Liemenė")
            if a.check_zone:
                checks.append("Zonos")
            rows.append(
                {
                    "id": a.id,
                    "video_name": video.original_name if video else "-",
                    "checks": ", ".join(checks) or "-",
                    "total_violations": a.total_violations or 0,
                    "status": a.status or "pending",
                    "created_at": a.created_at,
                }
            )
        return rows
    finally:
        db.close()


def delete_analysis(analysis_id):
    db = SessionLocal()
    try:
        analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
        if not analysis:
            raise ValueError("Analizė nerasta")

        if analysis.annotated_video_path:
            Path(analysis.annotated_video_path).unlink(missing_ok=True)

        db.query(Violation).filter(Violation.analysis_id == analysis_id).delete()
        db.delete(analysis)
        db.commit()
    finally:
        db.close()
