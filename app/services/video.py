import cv2


def get_video_info(filepath):
    cap = cv2.VideoCapture(str(filepath))
    if not cap.isOpened():
        return None

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()

    duration = frame_count / fps if fps > 0 else 0
    return {
        "width": width,
        "height": height,
        "fps": fps,
        "frame_count": frame_count,
        "duration_sec": duration,
    }


def extract_first_frame(video_path, output_path):
    cap = cv2.VideoCapture(str(video_path))
    ok, frame = cap.read()
    cap.release()
    if not ok:
        return False
    cv2.imwrite(str(output_path), frame)
    return True


def compute_analysis_resolution(width, height, max_w, max_h):
    scale = min(max_w / width, max_h / height, 1.0)
    return int(width * scale), int(height * scale)
