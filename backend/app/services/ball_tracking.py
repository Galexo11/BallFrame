"""Ball tracking with crop-YOLO, visual tracker, Kalman, and appearance gating."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from app.models import BallSeed, TrackPath, TrackPoint
from app.services.ball_detection import (
    DetectionCandidate,
    detections_near_point,
    select_best_candidate,
)

ProgressCallback = Callable[[int, int, str], None]
CancelCallback = Callable[[], bool]


@dataclass
class TrackConfig:
    detect_interval: int = 2
    max_coast_frames: int = 180
    max_distance_ratio: float = 0.10
    max_speed_ratio: float = 0.08  # fraction of diagonal per frame
    # Cap how many coast frames count toward jump distance (stops teleport locks).
    max_jump_frames: int = 5
    # Absolute max jump as fraction of frame diagonal (blocks wrong-object teleports).
    max_jump_diag_ratio: float = 0.048
    # After a long coast, walk toward a new lock this far per frame (no snap).
    reacquire_step_ratio: float = 0.022
    # Distance (diag fraction) at which a soft pull becomes a hard lock.
    reacquire_lock_ratio: float = 0.018
    yolo_conf: float = 0.10
    min_keep_conf: float = 0.08
    min_contain_conf: float = 0.05
    crop_size: int = 720
    search_crop_size: int = 1000
    reacquire_every: int = 1
    crop_upscale: float = 1.45
    # Appearance / size gates vs the user-seeded ball.
    min_appearance: float = 0.42
    min_appearance_search: float = 0.55
    size_ratio_min: float = 0.40
    size_ratio_max: float = 2.6
    search_distance_ratio: float = 0.12
    # False for flat / cinematic sources (no equirect wrap).
    equirect_wrap: bool = True


@dataclass
class AppearanceRef:
    hist: np.ndarray
    size: float


def wrap_dx(x1: float, x2: float, width: int) -> float:
    """Shortest horizontal delta on an equirectangular frame."""
    dx = x2 - x1
    half = width / 2.0
    if dx > half:
        dx -= width
    elif dx < -half:
        dx += width
    return dx


def equirect_distance(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    width: int,
    *,
    wrap: bool = True,
) -> float:
    dx = wrap_dx(x1, x2, width) if wrap else (x2 - x1)
    dy = y2 - y1
    return float(np.hypot(dx, dy))


def clamp_point(
    x: float,
    y: float,
    width: int,
    height: int,
    *,
    wrap: bool = True,
) -> tuple[float, float]:
    if wrap:
        x = x % width
        if x < 0:
            x += width
    else:
        x = float(np.clip(x, 0.0, width - 1.0))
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
    max_jump_diag_ratio: float = 0.048,
    *,
    wrap: bool = True,
) -> bool:
    diagonal = float(np.hypot(width, height))
    speed_budget = diagonal * max_speed_ratio * max(1, frames_elapsed)
    hard_cap = diagonal * max_jump_diag_ratio
    max_dist = min(speed_budget, hard_cap)
    return (
        equirect_distance(prev_x, prev_y, next_x, next_y, width, wrap=wrap) <= max_dist
    )


def step_toward(
    from_x: float,
    from_y: float,
    to_x: float,
    to_y: float,
    width: int,
    height: int,
    max_step: float,
    *,
    wrap: bool = True,
) -> tuple[float, float]:
    """Move at most max_step pixels from A toward B (equirect-aware in x)."""
    dist = equirect_distance(from_x, from_y, to_x, to_y, width, wrap=wrap)
    if dist <= 1e-6 or dist <= max_step:
        return float(to_x), float(to_y)
    t = max_step / dist
    dx = wrap_dx(from_x, to_x, width) if wrap else (to_x - from_x)
    dy = to_y - from_y
    return clamp_point(from_x + dx * t, from_y + dy * t, width, height, wrap=wrap)


def _clip_box(
    x1: float, y1: float, x2: float, y2: float, width: int, height: int
) -> tuple[int, int, int, int] | None:
    xa = int(max(0, min(width - 1, round(x1))))
    ya = int(max(0, min(height - 1, round(y1))))
    xb = int(max(0, min(width, round(x2))))
    yb = int(max(0, min(height, round(y2))))
    if xb - xa < 4 or yb - ya < 4:
        return None
    return xa, ya, xb, yb


def extract_appearance(
    frame: np.ndarray,
    bbox: list[float],
) -> AppearanceRef | None:
    height, width = frame.shape[:2]
    clipped = _clip_box(bbox[0], bbox[1], bbox[2], bbox[3], width, height)
    if clipped is None:
        return None
    x1, y1, x2, y2 = clipped
    patch = frame[y1:y2, x1:x2]
    if patch.size == 0:
        return None
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv2.normalize(hist, hist, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
    size = float(np.hypot(x2 - x1, y2 - y1))
    return AppearanceRef(hist=hist, size=max(size, 1.0))


def appearance_similarity(
    frame: np.ndarray,
    candidate: DetectionCandidate,
    ref: AppearanceRef | None,
) -> float:
    if ref is None:
        return 1.0
    other = extract_appearance(frame, [candidate.x1, candidate.y1, candidate.x2, candidate.y2])
    if other is None:
        return 0.0
    score = float(cv2.compareHist(ref.hist, other.hist, cv2.HISTCMP_CORREL))
    return max(0.0, min(1.0, (score + 1.0) * 0.5))  # map [-1,1] → [0,1]


def size_compatible(candidate: DetectionCandidate, ref_size: float, cfg: TrackConfig) -> bool:
    size = float(np.hypot(candidate.width, candidate.height))
    if ref_size <= 1:
        return True
    ratio = size / ref_size
    return cfg.size_ratio_min <= ratio <= cfg.size_ratio_max


def score_track_candidate(
    candidate: DetectionCandidate,
    *,
    anchor_x: float,
    anchor_y: float,
    width: int,
    height: int,
    appearance: float,
    wrap: bool = True,
) -> float:
    diag = float(np.hypot(width, height))
    dist = equirect_distance(
        anchor_x, anchor_y, candidate.cx, candidate.cy, width, wrap=wrap
    )
    norm = dist / diag if diag > 0 else dist
    roundness = 1.0 - min(1.0, abs(candidate.aspect - 1.0))
    return (
        candidate.confidence * 1.1
        + appearance * 1.6
        + roundness * 0.25
        - norm * 2.8
    )


def choose_detection(
    candidates: list[DetectionCandidate],
    pred_x: float,
    pred_y: float,
    width: int,
    height: int,
    config: TrackConfig,
    *,
    frames_elapsed: int = 1,
    max_distance_ratio: float | None = None,
    frame: np.ndarray | None = None,
    appearance_ref: AppearanceRef | None = None,
    ref_size: float | None = None,
    searching: bool = False,
) -> DetectionCandidate | None:
    """Pick a detection near the prediction that also matches ball appearance/size."""
    dist_ratio = (
        config.max_distance_ratio if max_distance_ratio is None else max_distance_ratio
    )
    # Geometric shortlist first.
    shortlist = select_best_candidate(
        candidates,
        click_x=pred_x,
        click_y=pred_y,
        frame_width=width,
        frame_height=height,
        max_distance_ratio=dist_ratio,
        min_conf=config.min_keep_conf,
        min_contain_conf=config.min_contain_conf,
    )
    # Rank all nearby candidates with appearance, not only the geometric best.
    diag = float(np.hypot(width, height))
    max_dist = diag * dist_ratio
    wrap = config.equirect_wrap
    pool = [
        c
        for c in candidates
        if equirect_distance(pred_x, pred_y, c.cx, c.cy, width, wrap=wrap) <= max_dist
        or (
            c.x1 <= pred_x <= c.x2 and c.y1 <= pred_y <= c.y2
        )
    ]
    if shortlist is not None and shortlist not in pool:
        pool.append(shortlist)
    if not pool:
        return None

    min_app = config.min_appearance_search if searching else config.min_appearance
    size_ref = ref_size if ref_size and ref_size > 0 else (
        appearance_ref.size if appearance_ref is not None else 0.0
    )
    jump_frames = max(1, min(frames_elapsed, config.max_jump_frames))

    ranked: list[tuple[float, DetectionCandidate]] = []
    for candidate in pool:
        if size_ref > 0 and not size_compatible(candidate, size_ref, config):
            continue
        if not is_plausible_jump(
            pred_x,
            pred_y,
            candidate.cx,
            candidate.cy,
            width,
            height,
            config.max_speed_ratio,
            frames_elapsed=jump_frames,
            max_jump_diag_ratio=config.max_jump_diag_ratio,
            wrap=wrap,
        ):
            continue
        app = (
            appearance_similarity(frame, candidate, appearance_ref)
            if frame is not None
            else 1.0
        )
        if app < min_app:
            continue
        score = score_track_candidate(
            candidate,
            anchor_x=pred_x,
            anchor_y=pred_y,
            width=width,
            height=height,
            appearance=app,
            wrap=wrap,
        )
        ranked.append((score, candidate))

    if not ranked:
        return None
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked[0][1]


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
        self.kf.processNoiseCov = np.eye(4, dtype=np.float32) * 1.2e-2
        self.kf.measurementNoiseCov = np.eye(2, dtype=np.float32) * 3.5e-1
        self.kf.errorCovPost = np.eye(4, dtype=np.float32)
        self.kf.statePost = np.array([[x], [y], [0.0], [0.0]], dtype=np.float32)

    def predict(self) -> tuple[float, float]:
        prediction = self.kf.predict()
        return float(prediction[0, 0]), float(prediction[1, 0])

    def correct(self, x: float, y: float) -> tuple[float, float]:
        estimate = self.kf.correct(np.array([[x], [y]], dtype=np.float32))
        return float(estimate[0, 0]), float(estimate[1, 0])

    def damp_velocity(self, factor: float = 0.85) -> None:
        """Slow prediction drift while coasting so we don't wander to false targets."""
        state = self.kf.statePost
        state[2, 0] *= factor
        state[3, 0] *= factor
        self.kf.statePost = state


def _create_visual_tracker() -> Any | None:
    for factory in (
        lambda: cv2.TrackerCSRT_create(),  # type: ignore[attr-defined]
        lambda: cv2.legacy.TrackerCSRT_create(),  # type: ignore[attr-defined]
        lambda: cv2.TrackerKCF_create(),  # type: ignore[attr-defined]
        lambda: cv2.legacy.TrackerKCF_create(),  # type: ignore[attr-defined]
    ):
        try:
            return factory()
        except Exception:
            continue
    return None


def _bbox_from_center(
    cx: float,
    cy: float,
    box: list[float] | None,
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    if box and len(box) == 4:
        x1, y1, x2, y2 = box
        bw = max(8.0, x2 - x1)
        bh = max(8.0, y2 - y1)
    else:
        bw = bh = max(24.0, min(width, height) * 0.015)
    # CSRT needs a larger patch than a tiny YOLO box on 8K equirect.
    bw = max(bw * 1.8, 40.0)
    bh = max(bh * 1.8, 40.0)
    x = int(max(0, min(width - 1, cx - bw / 2)))
    y = int(max(0, min(height - 1, cy - bh / 2)))
    w = int(max(16, min(width - x, bw)))
    h = int(max(16, min(height - y, bh)))
    return x, y, w, h


def _init_visual_tracker(
    frame: np.ndarray,
    cx: float,
    cy: float,
    bbox: list[float] | None,
    width: int,
    height: int,
) -> Any | None:
    tracker = _create_visual_tracker()
    if tracker is None:
        return None
    rect = _bbox_from_center(cx, cy, bbox, width, height)
    try:
        tracker.init(frame, rect)
        return tracker
    except Exception:
        return None


def _update_visual_tracker(
    tracker: Any,
    frame: np.ndarray,
) -> tuple[float, float, list[float]] | None:
    try:
        ok, rect = tracker.update(frame)
    except Exception:
        return None
    if not ok:
        return None
    x, y, w, h = [float(v) for v in rect]
    if w <= 1 or h <= 1:
        return None
    return x + w / 2.0, y + h / 2.0, [x, y, x + w, y + h]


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
        frame_count = max(1, seed.frame_index + 1)

    kalman = KalmanBallFilter(seed.cx, seed.cy)
    points: list[TrackPoint] = []
    frames_since_detect = 0
    last_good_x, last_good_y = seed.cx, seed.cy
    last_bbox = list(seed.bbox)
    last_conf = float(max(seed.confidence, 0.35))
    visual_tracker: Any | None = None
    appearance_ref: AppearanceRef | None = None
    ref_size = float(np.hypot(seed.bbox[2] - seed.bbox[0], seed.bbox[3] - seed.bbox[1]))

    try:
        for frame_idx in range(frame_count):
            if should_cancel and should_cancel():
                raise RuntimeError("Tracking cancelled.")

            ok, frame = capture.read()
            if not ok or frame is None:
                break

            wrap = cfg.equirect_wrap
            pred_x, pred_y = kalman.predict()
            pred_x, pred_y = clamp_point(pred_x, pred_y, width, height, wrap=wrap)

            status = "predicted"
            conf = max(0.05, last_conf * 0.97)
            x, y = pred_x, pred_y
            bbox = last_bbox
            got_measurement = False

            if frame_idx == 0:
                x, y = kalman.correct(seed.cx, seed.cy)
                x, y = clamp_point(x, y, width, height, wrap=wrap)
                conf = float(max(seed.confidence, 0.35))
                status = "detected" if seed.source == "yolo" else "seed"
                bbox = list(seed.bbox)
                last_good_x, last_good_y = x, y
                last_bbox = bbox
                last_conf = conf
                frames_since_detect = 0
                appearance_ref = extract_appearance(frame, bbox)
                if appearance_ref is not None:
                    ref_size = appearance_ref.size
                visual_tracker = _init_visual_tracker(frame, x, y, bbox, width, height)
                got_measurement = True
            else:
                searching = frames_since_detect >= cfg.detect_interval
                run_yolo = (
                    frame_idx % cfg.detect_interval == 0
                    or (searching and frame_idx % cfg.reacquire_every == 0)
                )
                crop = cfg.search_crop_size if searching else cfg.crop_size

                if run_yolo:
                    candidates = detections_near_point(
                        frame,
                        pred_x,
                        pred_y,
                        crop_size=crop,
                        conf=cfg.yolo_conf,
                        upscale=cfg.crop_upscale,
                    )
                    if not candidates and searching:
                        candidates = detections_near_point(
                            frame,
                            last_good_x,
                            last_good_y,
                            crop_size=cfg.search_crop_size,
                            conf=cfg.yolo_conf,
                            upscale=cfg.crop_upscale,
                        )

                    jump_frames = max(1, min(frames_since_detect, cfg.max_jump_frames))
                    dist_ratio = (
                        cfg.search_distance_ratio if searching else cfg.max_distance_ratio
                    )
                    best = choose_detection(
                        candidates,
                        pred_x,
                        pred_y,
                        width,
                        height,
                        cfg,
                        frames_elapsed=jump_frames,
                        max_distance_ratio=dist_ratio,
                        frame=frame,
                        appearance_ref=appearance_ref,
                        ref_size=ref_size,
                        searching=searching,
                    )
                    if best is None and searching and candidates:
                        best = choose_detection(
                            candidates,
                            last_good_x,
                            last_good_y,
                            width,
                            height,
                            cfg,
                            frames_elapsed=jump_frames,
                            max_distance_ratio=dist_ratio,
                            frame=frame,
                            appearance_ref=appearance_ref,
                            ref_size=ref_size,
                            searching=True,
                        )

                    if best is not None:
                        # Final hard gate vs last good lock (no teleports).
                        if is_plausible_jump(
                            last_good_x,
                            last_good_y,
                            best.cx,
                            best.cy,
                            width,
                            height,
                            cfg.max_speed_ratio,
                            frames_elapsed=jump_frames,
                            max_jump_diag_ratio=cfg.max_jump_diag_ratio,
                            wrap=wrap,
                        ):
                            diag = float(np.hypot(width, height))
                            from_x = points[-1].x if points else last_good_x
                            from_y = points[-1].y if points else last_good_y
                            dist_from_pub = equirect_distance(
                                from_x, from_y, best.cx, best.cy, width, wrap=wrap
                            )
                            lock_dist = diag * cfg.reacquire_lock_ratio
                            # After coasting, walk toward the lock instead of snapping.
                            soft_reacquire = searching and dist_from_pub > lock_dist
                            if soft_reacquire:
                                step = diag * cfg.reacquire_step_ratio
                                aim_x, aim_y = step_toward(
                                    from_x,
                                    from_y,
                                    best.cx,
                                    best.cy,
                                    width,
                                    height,
                                    step,
                                    wrap=wrap,
                                )
                                x, y = kalman.correct(aim_x, aim_y)
                                x, y = clamp_point(x, y, width, height, wrap=wrap)
                                conf = float(best.confidence) * 0.65
                                status = "coasting"
                                bbox = [best.x1, best.y1, best.x2, best.y2]
                                last_good_x, last_good_y = x, y
                                last_bbox = bbox
                                last_conf = conf
                                # Keep searching until we are close enough to hard-lock.
                                frames_since_detect = max(
                                    cfg.detect_interval, frames_since_detect
                                )
                                got_measurement = True
                            else:
                                x, y = kalman.correct(best.cx, best.cy)
                                x, y = clamp_point(x, y, width, height, wrap=wrap)
                                conf = float(best.confidence)
                                status = "detected"
                                bbox = [best.x1, best.y1, best.x2, best.y2]
                                last_good_x, last_good_y = x, y
                                last_bbox = bbox
                                last_conf = conf
                                frames_since_detect = 0
                                # Slowly refresh appearance so lighting shifts are OK,
                                # but never replace with a clearly different object.
                                refreshed = extract_appearance(frame, bbox)
                                if refreshed is not None and appearance_ref is not None:
                                    blend = 0.15
                                    appearance_ref = AppearanceRef(
                                        hist=(1.0 - blend) * appearance_ref.hist
                                        + blend * refreshed.hist,
                                        size=(1.0 - blend) * appearance_ref.size
                                        + blend * refreshed.size,
                                    )
                                    ref_size = appearance_ref.size
                                elif refreshed is not None:
                                    appearance_ref = refreshed
                                    ref_size = refreshed.size
                                visual_tracker = _init_visual_tracker(
                                    frame, x, y, bbox, width, height
                                )
                                got_measurement = True

                if not got_measurement and visual_tracker is not None:
                    tracked = _update_visual_tracker(visual_tracker, frame)
                    if tracked is not None:
                        tx, ty, tb = tracked
                        tx, ty = clamp_point(tx, ty, width, height, wrap=wrap)
                        # Reject visual drift that no longer looks like the ball.
                        vis_cand = DetectionCandidate(
                            tb[0], tb[1], tb[2], tb[3], 0.5, 32, "sports ball"
                        )
                        app = appearance_similarity(frame, vis_cand, appearance_ref)
                        size_ok = size_compatible(vis_cand, ref_size, cfg) if ref_size else True
                        if (
                            app >= cfg.min_appearance * 0.65
                            and size_ok
                            and is_plausible_jump(
                                last_good_x,
                                last_good_y,
                                tx,
                                ty,
                                width,
                                height,
                                cfg.max_speed_ratio,
                                frames_elapsed=1,
                                max_jump_diag_ratio=cfg.max_jump_diag_ratio,
                                wrap=wrap,
                            )
                        ):
                            x, y = kalman.correct(tx, ty)
                            x, y = clamp_point(x, y, width, height, wrap=wrap)
                            bbox = tb
                            conf = max(0.25, last_conf * 0.9)
                            status = "tracked"
                            last_good_x, last_good_y = x, y
                            last_bbox = bbox
                            last_conf = conf
                            frames_since_detect = 0
                            got_measurement = True
                        else:
                            visual_tracker = None

                if not got_measurement:
                    frames_since_detect += 1
                    kalman.damp_velocity(0.88 if searching else 0.95)
                    if frames_since_detect <= cfg.max_coast_frames:
                        status = (
                            "predicted"
                            if frames_since_detect < cfg.detect_interval
                            else "coasting"
                        )
                        # Prefer holding near last good over wild prediction drift.
                        if searching:
                            blend = 0.12
                            if wrap:
                                x = last_good_x + wrap_dx(last_good_x, pred_x, width) * blend
                            else:
                                x = last_good_x + (pred_x - last_good_x) * blend
                            y = last_good_y + (pred_y - last_good_y) * blend
                            x, y = clamp_point(x, y, width, height, wrap=wrap)
                        else:
                            x, y = pred_x, pred_y
                        conf = max(
                            0.05, last_conf * (0.9 if status == "predicted" else 0.75)
                        )
                    else:
                        status = "lost"
                        x, y = last_good_x, last_good_y
                        conf = 0.0
                        visual_tracker = None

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
