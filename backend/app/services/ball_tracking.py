"""Ball tracking with periodic YOLO detection and Kalman motion prediction."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from app.models import BallSeed, TrackPath, TrackPoint
from app.services.ball_detection import (
    DetectionCandidate,
    run_yolo_detections,
    select_best_candidate,
)

ProgressCallback = Callable[[int, int, str], None]
CancelCallback = Callable[[], bool]


@dataclass
class TrackConfig:
    detect_interval: int = 5
    max_coast_frames: int = 45
    max_distance_ratio: float = 0.10
    max_speed_ratio: float = 0.08  # fraction of diagonal per frame
    yolo_conf: float = 0.15


class KalmanBallFilter:
    """Constant-velocity Kalman filter for ball (x, y)."""

    def __init__(self, x: float, y: float) -> None:
        self.kf = cv2.KalmanFilter(4, 2)
        self.kf.transitionMatrix = np.array(
            [
                [1, 0, 1, 0],
                [0, 1, 0, 1],
                [0, 0, 1, 0],
                [0, 0, 0, 1],
            ],
            dtype=np.float32,
        )
        self.kf.measurementMatrix = np.array(
            [[1, 0, 0, 0], [0, 1, 0, 0]],
            dtype=np.float32,
        )
        self.kf.processNoiseCov = np.eye(4, dtype=np.float32) * 1e-2
        self.kf.measurementNoiseCov = np.eye(2, dtype=np.float32) * 5e-1
        self.kf.errorCovPost = np.eye(4, dtype=np.float32)
        self.kf.statePost = np.array([[x], [y], [0.0], [0.0]], dtype=np.float32)

    def predict(self) -> tuple[float, float]:
        prediction = self.kf.predict()
        return float(prediction[0, 0]), float(prediction[1, 0])

    def correct(self, x: float, y: float) -> tuple[float, float]:
        estimate = self.kf.correct(np.array([[x], [y]], dtype=np.float32))
        return float(estimate[0, 0]), float(estimate[1, 0])

    @property
    def velocity(self) -> tuple[float, float]:
        state = self.kf.statePost
        return float(state[2, 0]), float(state[3, 0])


def wrap_dx(x1: float, x2: float, width: int) -> float:
    """Shortest horizontal delta on an equirectangular frame."""
    dx = x2 - x1
    half = width / 2.0
    if dx > half:
        dx -= width
    elif dx < -half:
        dx += width
    return dx


def equirect_distance(x1: float, y1: float, x2: float, y2: float, width: int) -> float:
    dx = wrap_dx(x1, x2, width)
    dy = y2 - y1
    return float(np.hypot(dx, dy))


def clamp_point(x: float, y: float, width: int, height: int) -> tuple[float, float]:
    x = x % width
    if x < 0:
        x += width
    y = float(np.clip(y, 0.0, height - 1.0))
    return float(x), y


def is_plausible_jump(
    prev_x: float,
    prev_y: float,
    next_x: float,
    next_y: float,
    width: int,
    height: int,
    max_speed_ratio: float,
    frames_elapsed: int = 1,
) -> bool:
    diagonal = float(np.hypot(width, height))
    max_dist = diagonal * max_speed_ratio * max(1, frames_elapsed)
    return equirect_distance(prev_x, prev_y, next_x, next_y, width) <= max_dist


def choose_detection(
    candidates: list[DetectionCandidate],
    pred_x: float,
    pred_y: float,
    width: int,
    height: int,
    config: TrackConfig,
) -> DetectionCandidate | None:
    # Reuse click-style selection around the predicted location.
    best = select_best_candidate(
        candidates,
        click_x=pred_x,
        click_y=pred_y,
        frame_width=width,
        frame_height=height,
        max_distance_ratio=config.max_distance_ratio,
    )
    if best is None:
        return None
    if not is_plausible_jump(
        pred_x,
        pred_y,
        best.cx,
        best.cy,
        width,
        height,
        config.max_speed_ratio,
        frames_elapsed=1,
    ):
        return None
    return best


def _low_confidence_ranges(points: list[TrackPoint]) -> list[list[int]]:
    """Flag coasting/lost stretches (not routine inter-detection prediction)."""
    ranges: list[list[int]] = []
    start: int | None = None
    for point in points:
        low = point.status in {"coasting", "lost"}
        if low and start is None:
            start = point.frame
        elif not low and start is not None:
            ranges.append([start, point.frame - 1])
            start = None
    if start is not None and points:
        ranges.append([start, points[-1].frame])
    return ranges


def track_ball(
    video_file: Path,
    seed: BallSeed,
    config: TrackConfig | None = None,
    on_progress: ProgressCallback | None = None,
    should_cancel: CancelCallback | None = None,
) -> TrackPath:
    cfg = config or TrackConfig()
    capture = cv2.VideoCapture(str(video_file))
    if not capture.isOpened():
        raise ValueError("Unable to open video for tracking.")

    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or seed.frame_width)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or seed.frame_height)
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if frame_count <= 0:
        # Fallback: count by reading (rare)
        frame_count = max(1, seed.frame_index + 1)

    kalman = KalmanBallFilter(seed.cx, seed.cy)
    points: list[TrackPoint] = []
    frames_since_detect = 0
    last_good_x, last_good_y = seed.cx, seed.cy
    last_bbox = list(seed.bbox)
    last_conf = float(seed.confidence)

    try:
        for frame_idx in range(frame_count):
            if should_cancel and should_cancel():
                raise RuntimeError("Tracking cancelled.")

            ok, frame = capture.read()
            if not ok or frame is None:
                break

            pred_x, pred_y = kalman.predict()
            pred_x, pred_y = clamp_point(pred_x, pred_y, width, height)

            status = "predicted"
            conf = max(0.05, last_conf * 0.95)
            x, y = pred_x, pred_y
            bbox = last_bbox

            run_detect = frame_idx == 0 or frame_idx % cfg.detect_interval == 0
            if frame_idx == 0:
                # Anchor first point to the user/YOLO seed.
                x, y = kalman.correct(seed.cx, seed.cy)
                x, y = clamp_point(x, y, width, height)
                conf = float(seed.confidence)
                status = "detected" if seed.source == "yolo" else "seed"
                bbox = list(seed.bbox)
                last_good_x, last_good_y = x, y
                last_bbox = bbox
                last_conf = conf
                frames_since_detect = 0
            elif run_detect:
                candidates = run_yolo_detections(frame, conf=cfg.yolo_conf)
                best = choose_detection(candidates, pred_x, pred_y, width, height, cfg)
                if best is not None and is_plausible_jump(
                    last_good_x,
                    last_good_y,
                    best.cx,
                    best.cy,
                    width,
                    height,
                    cfg.max_speed_ratio,
                    frames_elapsed=max(1, frames_since_detect),
                ):
                    x, y = kalman.correct(best.cx, best.cy)
                    x, y = clamp_point(x, y, width, height)
                    conf = float(best.confidence)
                    status = "detected"
                    bbox = [best.x1, best.y1, best.x2, best.y2]
                    last_good_x, last_good_y = x, y
                    last_bbox = bbox
                    last_conf = conf
                    frames_since_detect = 0
                else:
                    frames_since_detect += 1
                    if frames_since_detect <= cfg.max_coast_frames:
                        status = "coasting"
                        x, y = pred_x, pred_y
                        conf = max(0.0, last_conf * 0.7)
                    else:
                        status = "lost"
                        x, y = last_good_x, last_good_y
                        conf = 0.0
            else:
                frames_since_detect += 1
                if frames_since_detect <= cfg.max_coast_frames:
                    # Normal gap between scheduled detections.
                    status = "predicted" if frames_since_detect < cfg.detect_interval else "coasting"
                    x, y = pred_x, pred_y
                    if status == "coasting":
                        conf = max(0.0, last_conf * 0.7)
                else:
                    status = "lost"
                    x, y = last_good_x, last_good_y
                    conf = 0.0

            points.append(
                TrackPoint(
                    frame=frame_idx,
                    x=x,
                    y=y,
                    confidence=conf,
                    status=status,
                    bbox=bbox,
                )
            )

            if on_progress and (frame_idx % 5 == 0 or frame_idx + 1 >= frame_count):
                on_progress(frame_idx + 1, frame_count, status)
    finally:
        capture.release()

    if not points:
        raise ValueError("No frames were tracked.")

    return TrackPath(
        video_id=seed.video_id,
        frame_width=width,
        frame_height=height,
        frame_count=len(points),
        detect_interval=cfg.detect_interval,
        points=points,
        low_confidence_ranges=_low_confidence_ranges(points),
    )
