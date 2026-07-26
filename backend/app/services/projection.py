"""Equirectangular pixel ↔ spherical yaw/pitch helpers."""

from __future__ import annotations

import math

# Keep the virtual camera away from equirectangular poles (heavy distortion).
DEFAULT_MAX_PITCH_RAD = math.radians(70.0)


def pixel_to_yaw_pitch(
    x: float,
    y: float,
    width: int,
    height: int,
) -> tuple[float, float]:
    """
    Convert equirectangular pixel coords to yaw/pitch in radians.

    yaw:  [-π, π)  (0 looks toward image center horizontally)
    pitch: [-π/2, π/2] (positive = up)
    """
    if width <= 0 or height <= 0:
        raise ValueError("Frame dimensions must be positive.")
    yaw = (x / width) * 2.0 * math.pi - math.pi
    pitch = (0.5 - (y / height)) * math.pi
    return yaw, pitch


def yaw_pitch_to_pixel(
    yaw: float,
    pitch: float,
    width: int,
    height: int,
) -> tuple[float, float]:
    x = ((yaw + math.pi) / (2.0 * math.pi)) * width
    y = (0.5 - (pitch / math.pi)) * height
    x = x % width
    if x < 0:
        x += width
    y = min(max(y, 0.0), float(height - 1))
    return x, y


def wrap_angle(angle: float) -> float:
    """Wrap angle to [-π, π)."""
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


def angular_delta(from_angle: float, to_angle: float) -> float:
    """Shortest signed delta from → to in [-π, π]."""
    return wrap_angle(to_angle - from_angle)


def clamp_pitch(pitch: float, max_pitch: float = DEFAULT_MAX_PITCH_RAD) -> float:
    return float(max(-max_pitch, min(max_pitch, pitch)))


def slerp_angle(current: float, target: float, alpha: float) -> float:
    """Interpolate angles with wrapping. alpha in [0, 1]."""
    alpha = max(0.0, min(1.0, alpha))
    return wrap_angle(current + angular_delta(current, target) * alpha)
