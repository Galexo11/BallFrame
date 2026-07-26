import numpy as np

from app.services.perspective import build_perspective_maps, render_perspective_frame


def test_maps_shape() -> None:
    map_x, map_y = build_perspective_maps(
        yaw=0.0,
        pitch=0.0,
        fov_deg=90.0,
        out_width=64,
        out_height=36,
        src_width=640,
        src_height=360,
    )
    assert map_x.shape == (36, 64)
    assert map_y.shape == (36, 64)


def test_center_ray_samples_equirect_center() -> None:
    map_x, map_y = build_perspective_maps(
        yaw=0.0,
        pitch=0.0,
        fov_deg=90.0,
        out_width=100,
        out_height=100,
        src_width=640,
        src_height=360,
    )
    # Center output pixel should look near equirect center.
    assert abs(float(map_x[50, 50]) - 320.0) < 3.0
    assert abs(float(map_y[50, 50]) - 180.0) < 3.0


def test_render_frame_size() -> None:
    frame = np.zeros((180, 360, 3), dtype=np.uint8)
    frame[:, :] = (10, 80, 10)
    out = render_perspective_frame(frame, 0.0, 0.0, 90.0, 128, 72)
    assert out.shape == (72, 128, 3)
