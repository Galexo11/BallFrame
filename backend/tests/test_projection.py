import math

import pytest

from app.services.projection import (
    angular_delta,
    clamp_pitch,
    pixel_to_yaw_pitch,
    wrap_angle,
    yaw_pitch_to_pixel,
)


def test_center_pixel_maps_to_origin() -> None:
    yaw, pitch = pixel_to_yaw_pitch(320, 180, 640, 360)
    assert yaw == 0.0
    assert pitch == 0.0


def test_top_center_is_positive_pitch() -> None:
    yaw, pitch = pixel_to_yaw_pitch(320, 0, 640, 360)
    assert abs(yaw) < 1e-9
    assert pitch == pytest.approx(math.pi / 2)


def test_roundtrip_pixel() -> None:
    yaw, pitch = pixel_to_yaw_pitch(100, 50, 640, 360)
    x, y = yaw_pitch_to_pixel(yaw, pitch, 640, 360)
    assert x == pytest.approx(100, abs=1e-6)
    assert y == pytest.approx(50, abs=1e-6)


def test_wrap_and_delta() -> None:
    assert wrap_angle(math.pi + 0.1) == pytest.approx(-math.pi + 0.1, abs=1e-9)
    # Crossing the ±π seam uses the short arc (~0.02 rad), not ~2π.
    assert abs(angular_delta(math.pi - 0.01, -math.pi + 0.01)) == pytest.approx(
        0.02, abs=1e-9
    )


def test_clamp_pitch() -> None:
    assert clamp_pitch(2.0, max_pitch=1.0) == 1.0
    assert clamp_pitch(-2.0, max_pitch=1.0) == -1.0
