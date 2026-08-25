import math

from app.models import TrackPath, TrackPoint
from app.services.camera_path import CameraConfig, build_camera_path


def _track(xs: list[float], ys: list[float] | None = None) -> TrackPath:
    ys = ys or [180.0] * len(xs)
    points = [
        TrackPoint(frame=i, x=x, y=ys[i], confidence=0.8, status="detected")
        for i, x in enumerate(xs)
    ]
    return TrackPath(
        video_id="a" * 32,
        frame_width=640,
        frame_height=360,
        frame_count=len(points),
        detect_interval=5,
        points=points,
        low_confidence_ranges=[],
    )


def test_camera_path_length_matches_track() -> None:
    track = _track([320 + i for i in range(20)])
    camera = build_camera_path(track)
    assert camera.frame_count == 20
    assert len(camera.points) == 20


def test_camera_moves_toward_ball_motion() -> None:
    track = _track([200 + i * 6 for i in range(30)])
    camera = build_camera_path(
        track,
        CameraConfig(dead_zone_rad=math.radians(1.0), ball_smooth=0.5),
    )
    assert camera.points[-1].yaw > camera.points[0].yaw


def test_pitch_clamped_away_from_poles() -> None:
    track = _track([320] * 10, ys=[2.0] * 10)
    camera = build_camera_path(track)
    max_pitch = math.radians(70.0)
    assert all(abs(p.pitch) <= max_pitch + 1e-6 for p in camera.points)


def test_dead_zone_keeps_camera_stable_for_tiny_moves() -> None:
    # Tiny oscillation around center should mostly stay in dead zone.
    xs = [320 + (1 if i % 2 == 0 else -1) for i in range(15)]
    track = _track(xs)
    camera = build_camera_path(
        track,
        CameraConfig(dead_zone_rad=math.radians(8.0), ball_smooth=1.0),
    )
    assert sum(1 for p in camera.points if p.in_dead_zone) >= 5


def test_holds_while_ball_stays_in_safe_frame() -> None:
    # Moderate wander around center should mostly hold (broadcast framing).
    xs = [320 + (8 if i % 2 == 0 else -8) for i in range(40)]
    track = _track(xs)
    camera = build_camera_path(track)
    hold_frac = sum(1 for p in camera.points if p.in_dead_zone) / len(camera.points)
    assert hold_frac >= 0.7


def test_default_fov_is_tighter_broadcast() -> None:
    track = _track([320 + i for i in range(10)])
    camera = build_camera_path(track)
    assert camera.fov_deg == 72.0


def test_ball_step_clamp_limits_reacquire_teleport() -> None:
    # Sudden track teleport should not yank camera aim in one frame.
    xs = [200.0] * 10 + [500.0] * 10
    track = _track(xs)
    camera = build_camera_path(track)
    # First frame after teleport: camera yaw change stays modest.
    dyaw = abs(camera.points[10].yaw - camera.points[9].yaw)
    assert dyaw < math.radians(5.0)
