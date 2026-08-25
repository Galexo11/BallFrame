"""Flat / cinematic source → 16:9 crop helpers (no equirect math)."""

from __future__ import annotations

import cv2
import numpy as np


def fit_16x9_crop(src_w: int, src_h: int) -> tuple[int, int]:
    """Largest even 16:9 window that fits inside the source frame."""
    if src_w <= 0 or src_h <= 0:
        raise ValueError("Invalid source dimensions for flat crop.")
    aspect = 16.0 / 9.0
    if src_w / src_h >= aspect:
        crop_h = src_h
        crop_w = int(round(crop_h * aspect))
    else:
        crop_w = src_w
        crop_h = int(round(crop_w / aspect))
    crop_w -= crop_w % 2
    crop_h -= crop_h % 2
    crop_w = max(2, min(src_w, crop_w))
    crop_h = max(2, min(src_h, crop_h))
    return crop_w, crop_h


def clamp_crop_center(
    cx: float,
    cy: float,
    crop_w: int,
    crop_h: int,
    src_w: int,
    src_h: int,
) -> tuple[float, float]:
    half_w = crop_w / 2.0
    half_h = crop_h / 2.0
    cx = float(np.clip(cx, half_w, src_w - half_w))
    cy = float(np.clip(cy, half_h, src_h - half_h))
    return cx, cy


def crop_flat_frame(
    frame: np.ndarray,
    cx: float,
    cy: float,
    out_width: int,
    out_height: int,
) -> np.ndarray:
    """Extract a 16:9 window around (cx, cy) and scale to the export size."""
    src_h, src_w = frame.shape[:2]
    crop_w, crop_h = fit_16x9_crop(src_w, src_h)
    cx, cy = clamp_crop_center(cx, cy, crop_w, crop_h, src_w, src_h)
    x1 = int(round(cx - crop_w / 2.0))
    y1 = int(round(cy - crop_h / 2.0))
    x1 = max(0, min(src_w - crop_w, x1))
    y1 = max(0, min(src_h - crop_h, y1))
    patch = frame[y1 : y1 + crop_h, x1 : x1 + crop_w]
    if patch.shape[1] != out_width or patch.shape[0] != out_height:
        patch = cv2.resize(patch, (out_width, out_height), interpolation=cv2.INTER_AREA)
    return patch
