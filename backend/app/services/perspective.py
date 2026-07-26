"""Equirectangular → perspective remapping for virtual camera frames."""

from __future__ import annotations

import math

import cv2
import numpy as np


def build_perspective_maps(
    yaw: float,
    pitch: float,
    fov_deg: float,
    out_width: int,
    out_height: int,
    src_width: int,
    src_height: int,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Build remap tables from a perspective virtual camera into equirectangular UVs.

    yaw/pitch in radians (same convention as projection.pixel_to_yaw_pitch).
    fov_deg is horizontal field of view.
    """
    if out_width <= 0 or out_height <= 0 or src_width <= 0 or src_height <= 0:
        raise ValueError("Invalid frame dimensions for perspective maps.")

    fov = math.radians(fov_deg)
    fx = 0.5 * out_width / math.tan(0.5 * fov)
    fy = fx

    xs = np.arange(out_width, dtype=np.float32)
    ys = np.arange(out_height, dtype=np.float32)
    grid_x, grid_y = np.meshgrid(xs, ys)

    # Camera space: x right, y up, z forward.
    x = (grid_x - out_width * 0.5) / fx
    y = -(grid_y - out_height * 0.5) / fy
    z = np.ones_like(x, dtype=np.float32)

    norm = np.sqrt(x * x + y * y + z * z)
    x /= norm
    y /= norm
    z /= norm

    # Pitch about X (positive pitch looks up), then yaw about Y.
    cos_p, sin_p = math.cos(pitch), math.sin(pitch)
    y1 = y * cos_p + z * sin_p
    z1 = -y * sin_p + z * cos_p
    x1 = x

    cos_y, sin_y = math.cos(yaw), math.sin(yaw)
    x2 = x1 * cos_y + z1 * sin_y
    y2 = y1
    z2 = -x1 * sin_y + z1 * cos_y

    lon = np.arctan2(x2, z2)
    lat = np.arcsin(np.clip(y2, -1.0, 1.0))

    # Match projection.py: yaw 0 / pitch 0 → frame center; +pitch → toward top.
    map_x = ((lon + math.pi) / (2.0 * math.pi)) * src_width
    map_y = (0.5 - lat / math.pi) * src_height

    return map_x.astype(np.float32), map_y.astype(np.float32)


def render_perspective_frame(
    equirect_bgr: np.ndarray,
    yaw: float,
    pitch: float,
    fov_deg: float,
    out_width: int,
    out_height: int,
) -> np.ndarray:
    src_h, src_w = equirect_bgr.shape[:2]
    map_x, map_y = build_perspective_maps(
        yaw, pitch, fov_deg, out_width, out_height, src_w, src_h
    )
    return cv2.remap(
        equirect_bgr,
        map_x,
        map_y,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_WRAP,
    )
