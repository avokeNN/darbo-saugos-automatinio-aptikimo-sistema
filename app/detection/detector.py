from app.config import (
    CLASS_HELMET,
    CLASS_NO_HELMET,
    CLASS_PERSON,
    CLASS_VEST,
    DETECTION_IMG_SIZE,
    DETECTION_IOU,
    MODEL_CONFIDENCE,
    MODEL_PATH,
    PERSON_LOW_CONF_MIN_HEIGHT_FRAC,
    PERSON_LOW_CONF_THRESHOLD,
    PERSON_MAX_ASPECT,
    PERSON_MIN_ASPECT,
    PERSON_MIN_CONF,
    PERSON_MIN_HEIGHT_FRAC,
    PPE_ASSOC_PADDING,
    PPE_MIN_CONF,
    SYNTH_FROM_PPE,
    SYNTH_MIN_CONF,
)
from app.geometry import iou

RELEVANT_CLASSES = [CLASS_PERSON, CLASS_HELMET, CLASS_NO_HELMET, CLASS_VEST]


class Detector:
    def __init__(self):
        import torch
        from ultralytics import YOLO

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = YOLO(str(MODEL_PATH))
        self.model.to(self.device)

        gpu_name = torch.cuda.get_device_name(0) if self.device == "cuda" else "nera"
        print(f"[Detector] Naudojamas: {self.device.upper()} | GPU: {gpu_name}")

    def detect(self, frame):
        results = self.model(
            frame,
            conf=MODEL_CONFIDENCE,
            iou=DETECTION_IOU,
            classes=RELEVANT_CLASSES,
            imgsz=DETECTION_IMG_SIZE,
            verbose=False,
            device=self.device,
        )

        persons, helmets, no_helmets, vests = [], [], [], []
        frame_height, frame_width = frame.shape[:2]

        if not results or results[0].boxes is None:
            return persons, helmets, no_helmets, vests

        for box in results[0].boxes:
            x1, y1, x2, y2 = box.xyxy[0].cpu().numpy()
            confidence = float(box.conf[0])
            class_id = int(box.cls[0])
            bbox = [float(x1), float(y1), float(x2), float(y2), confidence]

            if class_id == CLASS_PERSON and confidence >= PERSON_MIN_CONF:
                if is_valid_person(bbox, frame_height):
                    persons.append(bbox)
            elif class_id == CLASS_HELMET and confidence >= PPE_MIN_CONF:
                helmets.append(bbox)
            elif class_id == CLASS_NO_HELMET and confidence >= PPE_MIN_CONF:
                no_helmets.append(bbox)
            elif class_id == CLASS_VEST and confidence >= PPE_MIN_CONF:
                vests.append(bbox)

        persons = remove_overlapping(persons, iou_threshold=0.65)

        if SYNTH_FROM_PPE:
            persons = add_missing_persons(persons, helmets + no_helmets, frame_width, frame_height)

        return persons, helmets, no_helmets, vests


def is_valid_person(box, frame_height):
    x1, y1, x2, y2, confidence = box
    width = x2 - x1
    height = y2 - y1

    if width <= 0 or height <= 0:
        return False

    height_frac = height / frame_height

    if height_frac < PERSON_MIN_HEIGHT_FRAC:
        return False

    if confidence < PERSON_LOW_CONF_THRESHOLD and height_frac < PERSON_LOW_CONF_MIN_HEIGHT_FRAC:
        return False

    aspect = width / height
    return PERSON_MIN_ASPECT <= aspect <= PERSON_MAX_ASPECT


def remove_overlapping(boxes, iou_threshold):
    if len(boxes) <= 1:
        return boxes

    sorted_boxes = sorted(boxes, key=lambda b: b[4], reverse=True)
    kept = []
    for box in sorted_boxes:
        if any(iou(box, k) > iou_threshold for k in kept):
            continue
        kept.append(box)
    return kept


def is_inside_box(ppe, box):
    box_x1, box_y1, box_x2, box_y2 = box[:4]
    pad_x = (box_x2 - box_x1) * PPE_ASSOC_PADDING
    pad_y = (box_y2 - box_y1) * PPE_ASSOC_PADDING

    center_x = (ppe[0] + ppe[2]) / 2
    center_y = (ppe[1] + ppe[3]) / 2

    inside_x = (box_x1 - pad_x) <= center_x <= (box_x2 + pad_x)
    inside_y = (box_y1 - pad_y) <= center_y <= (box_y2 + pad_y)
    return inside_x and inside_y


def make_person_from_head(head, frame_width, frame_height):
    head_x1, head_y1, head_x2, head_y2, confidence = head
    head_width = head_x2 - head_x1
    head_height = head_y2 - head_y1
    center_x = (head_x1 + head_x2) / 2

    body_width = head_width * 2.5
    body_height = head_height * 7.0
    top_y = max(0, head_y1 - head_height * 0.15)

    return [
        max(0, center_x - body_width / 2),
        top_y,
        min(frame_width, center_x + body_width / 2),
        min(frame_height, top_y + body_height),
        confidence * 0.75,
    ]


def add_missing_persons(persons, heads, frame_width, frame_height):
    synthetic_persons = []
    for head in heads:
        if head[4] < SYNTH_MIN_CONF:
            continue
        if any(is_inside_box(head, p) for p in persons):
            continue
        synthetic_persons.append(make_person_from_head(head, frame_width, frame_height))

    if synthetic_persons:
        synthetic_persons = remove_overlapping(synthetic_persons, iou_threshold=0.3)
    return persons + synthetic_persons


def distance_score(ppe, box, expected_y_relative):
    if not is_inside_box(ppe, box):
        return 0.0

    box_x1, box_y1, box_x2, box_y2 = box[:4]
    box_width = box_x2 - box_x1
    box_height = box_y2 - box_y1

    expected_x = (box_x1 + box_x2) / 2
    expected_y = box_y1 + box_height * expected_y_relative
    center_x = (ppe[0] + ppe[2]) / 2
    center_y = (ppe[1] + ppe[3]) / 2

    diagonal = (box_width * box_width + box_height * box_height) ** 0.5
    if diagonal <= 0:
        return 0.0

    dx = (center_x - expected_x) / diagonal
    dy = (center_y - expected_y) / diagonal
    distance = (dx * dx + dy * dy) ** 0.5
    return 1.0 / (1.0 + distance)


def find_best_match(ppe_list, person_boxes, expected_y_relative):
    assignments = []
    for ppe in ppe_list:
        best_index = None
        best_score = 0.0
        for i, box in enumerate(person_boxes):
            score = distance_score(ppe, box, expected_y_relative)
            if score > best_score:
                best_score = score
                best_index = i
        assignments.append(best_index)
    return assignments


def associate_ppe(person_boxes, helmets, no_helmets, vests):
    person_count = len(person_boxes)
    if person_count == 0:
        return {}

    helmet_confidence = [0.0] * person_count
    no_helmet_confidence = [0.0] * person_count
    has_vest = [False] * person_count

    for index, helmet in zip(find_best_match(helmets, person_boxes, 0.10), helmets, strict=True):
        if index is not None and helmet[4] > helmet_confidence[index]:
            helmet_confidence[index] = helmet[4]

    for index, no_helmet in zip(find_best_match(no_helmets, person_boxes, 0.10), no_helmets, strict=True):
        if index is not None and no_helmet[4] > no_helmet_confidence[index]:
            no_helmet_confidence[index] = no_helmet[4]

    for index in find_best_match(vests, person_boxes, 0.40):
        if index is not None:
            has_vest[index] = True

    return {
        i: {
            "has_helmet": helmet_confidence[i] > no_helmet_confidence[i],
            "has_vest": has_vest[i],
        }
        for i in range(person_count)
    }
