from app.services.camera_path import build_camera_path
from app.services.flat_crop import fit_16x9_crop
from app.models import TrackPath, TrackPoint


def test_fit_16x9_inside_cinematic_frame() -> None:
    # 2.35:1-ish source — crop height is even for encoders
    crop_w, crop_h = fit_16x9_crop(1920, 817)
    assert crop_h == 816
    assert abs(crop_w / crop_h - 16 / 9) < 0.02
    assert crop_w <= 1920
    assert crop_w % 2 == 0 and crop_h % 2 == 0


def test_flat_camera_path_has_crop_centers() -> None:
    points = [
        TrackPoint(frame=i, x=400 + i * 3, y=400, confidence=0.8, status="detected")
        for i in range(20)
    ]
    track = TrackPath(
        video_id="a" * 32,
        frame_width=1920,
        frame_height=817,
        frame_count=len(points),
        detect_interval=2,
        points=points,
        low_confidence_ranges=[],
    )
    camera = build_camera_path(track, video_mode="flat")
    assert camera.video_mode == "flat"
    assert all(p.crop_cx is not None and p.crop_cy is not None for p in camera.points)
