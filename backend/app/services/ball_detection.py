"""Initial football detection near a user click (pretrained YOLO)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

# COCO class id for sports ball
SPORTS_BALL_CLASS_ID = 32
# YOLO26: newest Ultralytics detect line (STAL helps small targets).
# Large for frequent tracking crops; X for the one-shot seed click on tiny 360° balls.
DEFAULT_MODEL_NAME = "yolo26l.pt"
CLICK_MODEL_NAME = "yolo26x.pt"

# Full-frame YOLO often misses tiny balls in high-res equirectangular video.
# Detecting inside a crop around the click is much more reliable.
CLICK_CROP_SIZES = (420, 640, 900)
CLICK_CONF = 0.12
CLICK_IMGSZ = 640
FULL_FRAME_CONF = 0.15
FULL_FRAME_IMGSZ = 1280
# Accept lower-conf boxes only when they clearly contain the click.
MIN_KEEP_CONF = 0.18
MIN_CONTAIN_CONF = 0.10


@dataclass(frozen=True)
class DetectionCandidate:
    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float
    class_id: int
    class_name: str

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2.0

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2.0

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def aspect(self) -> float:
        if self.height <= 1e-6:
            return 999.0
        return self.width / self.height


def point_in_box(x: float, y: float, candidate: DetectionCandidate) -> bool:
    return candidate.x1 <= x <= candidate.x2 and candidate.y1 <= y <= candidate.y2


def distance(ax: float, ay: float, bx: float, by: float) -> float:
    return float(np.hypot(ax - bx, ay - by))


def is_plausible_ball_shape(
    candidate: DetectionCandidate,
    frame_width: int,
    frame_height: int,
) -> bool:
    """Drop elongated / tiny / huge false positives (heads, ads, lights)."""
    if candidate.width < 6 or candidate.height < 6:
        return False
    aspect = candidate.aspect
    if aspect < 0.55 or aspect > 1.85:
        return False
    # Relative to frame: ball shouldn't be enormous on equirect footage.
    diag = float(np.hypot(frame_width, frame_height))
    box_diag = float(np.hypot(candidate.width, candidate.height))
    if box_diag > diag * 0.18:
        return False
    if box_diag < 8:
        return False
    return True


def score_candidate(
    candidate: DetectionCandidate,
    click_x: float,
    click_y: float,
    frame_diagonal: float,
) -> float:
    """Higher is better. Prefer boxes containing the click, then nearby + confident."""
    dist = distance(candidate.cx, candidate.cy, click_x, click_y)
    norm_dist = dist / frame_diagonal if frame_diagonal > 0 else dist
    contain = point_in_box(click_x, click_y, candidate)
    contain_bonus = 1.25 if contain else 0.0
    # Rounder boxes look more like a ball.
    aspect_pen = abs(math_log_aspect(candidate.aspect)) * 0.15
    # Prefer mid-size detections over speckles.
    size_norm = box_diag(candidate) / frame_diagonal if frame_diagonal > 0 else 0.0
    size_bonus = 0.12 if 0.004 <= size_norm <= 0.06 else 0.0
    return contain_bonus + candidate.confidence * 1.35 - (norm_dist * 3.5) - aspect_pen + size_bonus


def math_log_aspect(aspect: float) -> float:
    return float(np.log(max(aspect, 1e-3)))


def box_diag(candidate: DetectionCandidate) -> float:
    return float(np.hypot(candidate.width, candidate.height))


def filter_candidates(
    candidates: list[DetectionCandidate],
    click_x: float,
    click_y: float,
    frame_width: int,
    frame_height: int,
    *,
    max_distance_ratio: float,
    min_conf: float = MIN_KEEP_CONF,
    min_contain_conf: float = MIN_CONTAIN_CONF,
) -> list[DetectionCandidate]:
    diagonal = float(np.hypot(frame_width, frame_height))
    max_dist = diagonal * max_distance_ratio
    kept: list[DetectionCandidate] = []
    for candidate in candidates:
        if not is_plausible_ball_shape(candidate, frame_width, frame_height):
            continue
        contains = point_in_box(click_x, click_y, candidate)
        near = distance(candidate.cx, candidate.cy, click_x, click_y) <= max_dist
        if not (contains or near):
            continue
        if contains and candidate.confidence >= min_contain_conf:
            kept.append(candidate)
        elif candidate.confidence >= min_conf:
            kept.append(candidate)
    return kept


def nms_candidates(
    candidates: list[DetectionCandidate],
    iou_threshold: float = 0.45,
) -> list[DetectionCandidate]:
    if len(candidates) <= 1:
        return list(candidates)
    ordered = sorted(candidates, key=lambda c: c.confidence, reverse=True)
    kept: list[DetectionCandidate] = []
    for candidate in ordered:
        if all(iou(candidate, other) < iou_threshold for other in kept):
            kept.append(candidate)
    return kept


def iou(a: DetectionCandidate, b: DetectionCandidate) -> float:
    x1 = max(a.x1, b.x1)
    y1 = max(a.y1, b.y1)
    x2 = min(a.x2, b.x2)
    y2 = min(a.y2, b.y2)
    inter_w = max(0.0, x2 - x1)
    inter_h = max(0.0, y2 - y1)
    inter = inter_w * inter_h
    if inter <= 0:
        return 0.0
    union = a.area + b.area - inter
    return inter / union if union > 0 else 0.0


def select_best_candidate(
    candidates: list[DetectionCandidate],
    click_x: float,
    click_y: float,
    frame_width: int,
    frame_height: int,
    max_distance_ratio: float = 0.20,
    *,
    min_conf: float = MIN_KEEP_CONF,
    min_contain_conf: float = MIN_CONTAIN_CONF,
) -> DetectionCandidate | None:
    nearby = filter_candidates(
        candidates,
        click_x,
        click_y,
        frame_width,
        frame_height,
        max_distance_ratio=max_distance_ratio,
        min_conf=min_conf,
        min_contain_conf=min_contain_conf,
    )
    if not nearby:
        return None

    diagonal = float(np.hypot(frame_width, frame_height))
    # If any box contains the click, only compete among those.
    containing = [c for c in nearby if point_in_box(click_x, click_y, c)]
    pool = containing if containing else nearby
    return max(pool, key=lambda c: score_candidate(c, click_x, click_y, diagonal))


def manual_seed_bbox(
    click_x: float,
    click_y: float,
    frame_width: int,
    frame_height: int,
    radius_ratio: float = 0.02,
) -> tuple[float, float, float, float]:
    """Fallback bbox centered on the click when YOLO finds no nearby ball."""
    radius = max(12.0, min(frame_width, frame_height) * radius_ratio)
    x1 = max(0.0, click_x - radius)
    y1 = max(0.0, click_y - radius)
    x2 = min(float(frame_width - 1), click_x + radius)
    y2 = min(float(frame_height - 1), click_y + radius)
    return x1, y1, x2, y2


def read_frame(path: Path, frame_index: int = 0) -> np.ndarray:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError("Unable to open video for ball detection.")
    try:
        if frame_index > 0:
            capture.set(cv2.CAP_PROP_POS_FRAMES, float(frame_index))
        ok, frame = capture.read()
        if not ok or frame is None:
            raise ValueError("Unable to read the selected video frame.")
        return frame
    finally:
        capture.release()


@lru_cache(maxsize=2)
def _load_model(model_name: str = DEFAULT_MODEL_NAME) -> Any:
    from ultralytics import YOLO

    return YOLO(model_name)


def detect_device() -> str:
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def run_yolo_detections(
    frame: np.ndarray,
    conf: float = FULL_FRAME_CONF,
    model_name: str = DEFAULT_MODEL_NAME,
    imgsz: int = FULL_FRAME_IMGSZ,
) -> list[DetectionCandidate]:
    model = _load_model(model_name)
    device = detect_device()
    results = model.predict(
        source=frame,
        conf=conf,
        classes=[SPORTS_BALL_CLASS_ID],
        imgsz=imgsz,
        verbose=False,
        device=device,
    )
    if not results:
        return []

    result = results[0]
    boxes = result.boxes
    if boxes is None or len(boxes) == 0:
        return []

    names = result.names or {}
    candidates: list[DetectionCandidate] = []
    xyxy = boxes.xyxy.cpu().numpy()
    confs = boxes.conf.cpu().numpy()
    clss = boxes.cls.cpu().numpy().astype(int)
    for (x1, y1, x2, y2), confidence, class_id in zip(xyxy, confs, clss, strict=False):
        candidates.append(
            DetectionCandidate(
                x1=float(x1),
                y1=float(y1),
                x2=float(x2),
                y2=float(y2),
                confidence=float(confidence),
                class_id=int(class_id),
                class_name=str(names.get(int(class_id), "sports ball")),
            )
        )
    return candidates


def _crop_around_click(
    frame: np.ndarray,
    click_x: float,
    click_y: float,
    crop_size: int = 640,
) -> tuple[np.ndarray, int, int]:
    height, width = frame.shape[:2]
    half = crop_size // 2
    x0 = int(round(click_x)) - half
    y0 = int(round(click_y)) - half
    x0 = max(0, min(x0, max(0, width - crop_size)))
    y0 = max(0, min(y0, max(0, height - crop_size)))
    x1 = min(width, x0 + crop_size)
    y1 = min(height, y0 + crop_size)
    crop = frame[y0:y1, x0:x1]
    return crop, x0, y0


def detections_near_point(
    frame: np.ndarray,
    center_x: float,
    center_y: float,
    crop_size: int = 640,
    conf: float = CLICK_CONF,
    imgsz: int = CLICK_IMGSZ,
    model_name: str = DEFAULT_MODEL_NAME,
    upscale: float = 1.0,
) -> list[DetectionCandidate]:
    """Run YOLO inside a crop around a point and map boxes to full-frame coords."""
    crop, offset_x, offset_y = _crop_around_click(
        frame, center_x, center_y, crop_size=crop_size
    )
    if crop.size == 0:
        return []

    scale = max(1.0, upscale)
    if scale > 1.01:
        crop = cv2.resize(
            crop,
            dsize=None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_CUBIC,
        )

    local = run_yolo_detections(crop, conf=conf, imgsz=imgsz, model_name=model_name)
    inv = 1.0 / scale
    return [
        DetectionCandidate(
            x1=c.x1 * inv + offset_x,
            y1=c.y1 * inv + offset_y,
            x2=c.x2 * inv + offset_x,
            y2=c.y2 * inv + offset_y,
            confidence=c.confidence,
            class_id=c.class_id,
            class_name=c.class_name,
        )
        for c in local
    ]


def _multiscale_click_detections(
    frame: np.ndarray,
    click_x: float,
    click_y: float,
) -> list[DetectionCandidate]:
    """Several crop sizes + light upscale so distant balls fill more of the tensor."""
    merged: list[DetectionCandidate] = []
    for crop_size in CLICK_CROP_SIZES:
        # Smaller crops get upscaled so a tiny ball becomes easier for YOLO.
        upscale = 1.6 if crop_size <= 480 else (1.25 if crop_size <= 640 else 1.0)
        merged.extend(
            detections_near_point(
                frame,
                click_x,
                click_y,
                crop_size=crop_size,
                conf=CLICK_CONF,
                imgsz=CLICK_IMGSZ,
                model_name=CLICK_MODEL_NAME,
                upscale=upscale,
            )
        )
    return nms_candidates(merged, iou_threshold=0.4)


def detect_ball_near_click(
    video_path: Path,
    click_x: float,
    click_y: float,
    frame_index: int = 0,
) -> dict[str, Any]:
    frame = read_frame(video_path, frame_index=frame_index)
    height, width = frame.shape[:2]

    if not (0 <= click_x < width and 0 <= click_y < height):
        raise ValueError(
            f"Click ({click_x:.1f}, {click_y:.1f}) is outside the frame "
            f"({width}x{height})."
        )

    # 1) Multi-scale crop + stronger YOLO around the click.
    raw_candidates = _multiscale_click_detections(frame, click_x, click_y)
    nearby = filter_candidates(
        raw_candidates,
        click_x,
        click_y,
        width,
        height,
        max_distance_ratio=0.06,
    )
    best = select_best_candidate(
        nearby,
        click_x,
        click_y,
        width,
        height,
        max_distance_ratio=0.06,
    )

    # 2) Fallback: full-frame pass at higher imgsz.
    if best is None:
        raw_candidates = run_yolo_detections(
            frame,
            conf=FULL_FRAME_CONF,
            imgsz=FULL_FRAME_IMGSZ,
            model_name=CLICK_MODEL_NAME,
        )
        nearby = filter_candidates(
            raw_candidates,
            click_x,
            click_y,
            width,
            height,
            max_distance_ratio=0.12,
        )
        best = select_best_candidate(
            nearby,
            click_x,
            click_y,
            width,
            height,
            max_distance_ratio=0.12,
        )

    if best is not None:
        return {
            "frame_index": frame_index,
            "frame_width": width,
            "frame_height": height,
            "click_x": click_x,
            "click_y": click_y,
            "cx": best.cx,
            "cy": best.cy,
            "bbox": [best.x1, best.y1, best.x2, best.y2],
            "confidence": best.confidence,
            "class_name": best.class_name,
            "source": "yolo",
            "device": detect_device(),
            # Report filtered near-click count (not every raw YOLO ghost).
            "candidate_count": len(nearby),
        }

    # 3) Manual seed still valid — tracking continues from the click.
    x1, y1, x2, y2 = manual_seed_bbox(click_x, click_y, width, height)
    return {
        "frame_index": frame_index,
        "frame_width": width,
        "frame_height": height,
        "click_x": click_x,
        "click_y": click_y,
        "cx": (x1 + x2) / 2.0,
        "cy": (y1 + y2) / 2.0,
        "bbox": [x1, y1, x2, y2],
        "confidence": 0.35,
        "class_name": "manual",
        "source": "manual",
        "device": detect_device(),
        "candidate_count": len(nearby),
        "message": (
            "YOLO did not detect a sports ball near the click "
            "(common on small/distant 360° balls). Using your click as the seed — "
            "tracking can still continue."
        ),
    }
