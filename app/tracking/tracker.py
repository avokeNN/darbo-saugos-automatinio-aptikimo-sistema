import cv2
import numpy as np

from app.geometry import iou


def get_histogram(frame, box):
    if frame is None:
        return None

    x1, y1, x2, y2 = [int(v) for v in box[:4]]
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(frame.shape[1], x2)
    y2 = min(frame.shape[0], y2)

    if x2 - x1 < 3 or y2 - y1 < 3:
        return None

    crop = frame[y1:y2, x1:x2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    histogram = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv2.normalize(histogram, histogram, 0, 1, cv2.NORM_MINMAX)
    return histogram.astype(np.float32)


def compare_histograms(hist1, hist2):
    if hist1 is None or hist2 is None:
        return 0.0
    return max(0.0, float(cv2.compareHist(hist1, hist2, cv2.HISTCMP_CORREL)))


class Track:
    def __init__(self, track_id, box, histogram=None):
        self.id = track_id
        self.box = list(box)
        self.velocity = [0.0, 0.0, 0.0, 0.0]
        self.age = 0
        self.histogram = histogram

    def update(self, new_box, histogram=None):
        alpha = 0.4
        for i in range(4):
            self.velocity[i] = alpha * (new_box[i] - self.box[i]) + (1 - alpha) * self.velocity[i]
        self.box = list(new_box)
        self.age = 0

        if histogram is not None:
            if self.histogram is None:
                self.histogram = histogram
            else:
                self.histogram = (0.7 * self.histogram + 0.3 * histogram).astype(np.float32)

    def predict(self):
        if self.age == 0:
            return self.box
        return [self.box[i] + self.velocity[i] * self.age for i in range(4)]


class SimpleTracker:
    def __init__(self, max_age, min_iou, reid_max_age, reid_threshold):
        self.tracks = {}
        self.lost_tracks = {}
        self.next_id = 1
        self.max_age = max_age
        self.min_iou = min_iou
        self.reid_max_age = reid_max_age
        self.reid_threshold = reid_threshold

    def update(self, detections, frame=None):
        if frame is not None:
            histograms = [get_histogram(frame, d[:4]) for d in detections]
        else:
            histograms = [None] * len(detections)

        if not detections:
            self.age_tracks()
            return []

        if not self.tracks:
            return self.create_initial_tracks(detections, histograms)

        results = self.match_and_update(detections, histograms)
        self.age_lost_tracks()
        return results

    def create_initial_tracks(self, detections, histograms):
        results = []
        for i, detection in enumerate(detections):
            track_id = self.try_reid(histograms[i])
            if track_id is None:
                track_id = self.next_id
                self.next_id += 1
                self.tracks[track_id] = Track(track_id, detection[:4], histograms[i])
            else:
                self.tracks[track_id] = self.lost_tracks.pop(track_id)
                self.tracks[track_id].update(detection[:4], histograms[i])
            results.append([*detection[:4], track_id])

        self.age_lost_tracks()
        return results

    def match_and_update(self, detections, histograms):
        from scipy.optimize import linear_sum_assignment

        track_ids = list(self.tracks.keys())
        track_boxes = [self.tracks[track_id].predict() for track_id in track_ids]
        det_boxes = [d[:4] for d in detections]

        cost_matrix = np.zeros((len(track_ids), len(det_boxes)))
        for i, track_box in enumerate(track_boxes):
            for j, det_box in enumerate(det_boxes):
                cost_matrix[i, j] = 1 - iou(track_box, det_box)

        row_indices, col_indices = linear_sum_assignment(cost_matrix)

        matched_tracks = set()
        matched_dets = set()
        results = []

        for row, col in zip(row_indices, col_indices, strict=True):
            if cost_matrix[row, col] < 1 - self.min_iou:
                track_id = track_ids[row]
                self.tracks[track_id].update(detections[col][:4], histograms[col])
                results.append([*detections[col][:4], track_id])
                matched_tracks.add(row)
                matched_dets.add(col)

        for j, detection in enumerate(detections):
            if j in matched_dets:
                continue

            reid_id = self.try_reid(histograms[j])
            if reid_id is not None:
                self.tracks[reid_id] = self.lost_tracks.pop(reid_id)
                self.tracks[reid_id].update(detection[:4], histograms[j])
                results.append([*detection[:4], reid_id])
            else:
                track_id = self.next_id
                self.next_id += 1
                self.tracks[track_id] = Track(track_id, detection[:4], histograms[j])
                results.append([*detection[:4], track_id])

        for i, track_id in enumerate(track_ids):
            if i in matched_tracks:
                continue
            self.tracks[track_id].age += 1
            if self.tracks[track_id].age > self.max_age:
                self.lost_tracks[track_id] = self.tracks.pop(track_id)
                self.lost_tracks[track_id].age = 0

        return results

    def try_reid(self, histogram):
        if histogram is None or not self.lost_tracks:
            return None

        best_id = None
        best_similarity = self.reid_threshold
        for track_id, track in self.lost_tracks.items():
            similarity = compare_histograms(track.histogram, histogram)
            if similarity > best_similarity:
                best_similarity = similarity
                best_id = track_id
        return best_id

    def age_tracks(self):
        for track_id in list(self.tracks):
            self.tracks[track_id].age += 1
            if self.tracks[track_id].age > self.max_age:
                self.lost_tracks[track_id] = self.tracks.pop(track_id)
                self.lost_tracks[track_id].age = 0
        self.age_lost_tracks()

    def age_lost_tracks(self):
        for track_id in list(self.lost_tracks):
            self.lost_tracks[track_id].age += 1
            if self.lost_tracks[track_id].age > self.reid_max_age:
                del self.lost_tracks[track_id]
