from app.services.ball_detection import (
    DetectionCandidate,
    manual_seed_bbox,
    score_candidate,
    select_best_candidate,
)


def _ball(x1: float, y1: float, x2: float, y2: float, conf: float) -> DetectionCandidate:
    return DetectionCandidate(
        x1=x1,
        y1=y1,
        x2=x2,
        y2=y2,
        confidence=conf,
        class_id=32,
        class_name="sports ball",
    )


def test_prefers_detection_containing_click() -> None:
    near = _ball(90, 90, 110, 110, 0.4)
    far = _ball(400, 300, 430, 330, 0.99)
    best = select_best_candidate(
        [far, near],
        click_x=100,
        click_y=100,
        frame_width=640,
        frame_height=360,
    )
    assert best is near


def test_rejects_far_detections() -> None:
    far = _ball(500, 300, 520, 320, 0.9)
    best = select_best_candidate(
        [far],
        click_x=40,
        click_y=40,
        frame_width=640,
        frame_height=360,
        max_distance_ratio=0.12,
    )
    assert best is None


def test_score_rewards_containment() -> None:
    inside = _ball(90, 90, 110, 110, 0.5)
    outside = _ball(120, 90, 140, 110, 0.5)
    diagonal = 640.0
    assert score_candidate(inside, 100, 100, diagonal) > score_candidate(
        outside, 100, 100, diagonal
    )


def test_manual_seed_bbox_clamped() -> None:
    x1, y1, x2, y2 = manual_seed_bbox(2, 2, 100, 100, radius_ratio=0.2)
    assert x1 == 0.0
    assert y1 == 0.0
    assert x2 > x1
    assert y2 > y1
