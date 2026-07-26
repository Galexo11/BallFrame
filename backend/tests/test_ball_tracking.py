from app.services.ball_detection import DetectionCandidate
from app.services.ball_tracking import (
    TrackConfig,
    choose_detection,
    equirect_distance,
    is_plausible_jump,
    wrap_dx,
)


def test_wrap_dx_shortest_path() -> None:
    assert wrap_dx(10, 20, 100) == 10
    assert wrap_dx(5, 95, 100) == -10
    assert wrap_dx(95, 5, 100) == 10


def test_equirect_distance_wraps() -> None:
    assert equirect_distance(5, 50, 95, 50, 100) == 10


def test_rejects_implausible_jump() -> None:
    assert is_plausible_jump(100, 100, 105, 100, 640, 360, max_speed_ratio=0.08)
    assert not is_plausible_jump(100, 100, 500, 300, 640, 360, max_speed_ratio=0.08)


def test_choose_detection_prefers_near_prediction() -> None:
    near = DetectionCandidate(90, 90, 110, 110, 0.4, 32, "sports ball")
    far = DetectionCandidate(400, 200, 430, 230, 0.99, 32, "sports ball")
    best = choose_detection(
        [far, near],
        pred_x=100,
        pred_y=100,
        width=640,
        height=360,
        config=TrackConfig(max_distance_ratio=0.12, max_speed_ratio=0.2),
    )
    assert best is near
