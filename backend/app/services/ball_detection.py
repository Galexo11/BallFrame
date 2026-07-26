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
DEFAULT_MODEL_NAME = "yolov8n.pt"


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


def point_in_box(x: float, y: float, candidate: DetectionCandidate) -> bool:
    return candidate.x1 <= x <= candidate.x2 and candidate.y1 <= y <= candidate.y2


def distance(ax: float, ay: float, bx: float, by: float) -> float:
    return float(np.hypot(ax - bx, ay - by))


def score_candidate(
    candidate: DetectionCandidate,
    click_x: float,
    click_y: float,
    frame_diagonal: float,
) -> float:
    """Higher is better. Prefer boxes containing the click, then nearby + confident."""
    dist = distance(candidate.cx, candidate.cy, click_x, click_y)
    norm_dist = dist / frame_diagonal if frame_diagonal > 0 else dist
    contain_bonus = 0.35 if point_in_box(click_x, click_y, candidate) else 0.0
    # Distance penalty dominates; confidence is secondary.
    return contain_bonus + candidate.confidence - (norm_dist * 2.0)


def select_best_candidate(
    candidates: list[DetectionCandidate],
    click_x: float,
    click_y: float,
    frame_width: int,
    frame_height: int,
    max_distance_ratio: float = 0.12,
) -> DetectionCandidate | None:
    if not candidates:
        return None

    diagonal = float(np.hypot(frame_width, frame_height))
    max_dist = diagonal * max_distance_ratio
    nearby = [
        c
        for c in candidates
        if distance(c.cx, c.cy, click_x, click_y) <= max_dist
        or point_in_box(click_x, click_y, c)
    ]
    pool = nearby if nearby else []
    if not pool:
        return None

    return max(pool, key=lambda c: score_candidate(c, click_x, click_y, diagonal))


def manual_seed_bbox(
    click_x: float,
    click_y: float,
    frame_width: int,
    frame_height: int,
    radius_ratio: float = 0.012,
) -> tuple[float, float, float, float]:
    """Fallback bbox centered on the click when YOLO finds no nearby ball."""
    radius = max(8.0, min(frame_width, frame_height) * radius_ratio)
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


@lru_cache(maxsize=1)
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
    conf: float = 0.15,
    model_name: str = DEFAULT_MODEL_NAME,
) -> list[DetectionCandidate]:
    model = _load_model(model_name)
    device = detect_device()
    results = model.predict(
        source=frame,
        conf=conf,
        classes=[SPORTS_BALL_CLASS_ID],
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

    candidates = run_yolo_detections(frame)
    best = select_best_candidate(candidates, click_x, click_y, width, height)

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
            "candidate_count": len(candidates),
        }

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
        "confidence": 0.0,
        "class_name": "manual",
        "source": "manual",
        "device": detect_device(),
        "candidate_count": len(candidates),
        "message": (
            "No sports-ball detection near the click; using the click as a manual seed."
        ),
    }
