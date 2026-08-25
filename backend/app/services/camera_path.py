"""Build a broadcast-style virtual-camera yaw/pitch path from a ball track.

The camera does NOT constantly chase the ball. Like a real match camera, it holds
still while the ball is comfortably inside the frame, then pans smoothly only when
the ball approaches the edge so it stays in view.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.models import CameraPath, CameraPoint, TrackPath
from app.services.projection import (
    DEFAULT_MAX_PITCH_RAD,
    angular_delta,
    clamp_pitch,
    pixel_to_yaw_pitch,
    slerp_angle,
    wrap_angle,
)

_HARD_LOCK = frozenset({"detected", "tracked"})
_COASTING = frozenset({"coasting", "lost"})


@dataclass(frozen=True)
class CameraConfig:
    # Horizontal FOV of the virtual 16:9 camera (must match renderer default).
    # Tighter than a full wide shot so the ball reads larger in the export.
    fov_deg: float = 72.0
    # Hold still while |ball-cam| is inside this fraction of half-FOV.
    safe_zone_frac: float = 0.50
    # Start panning when ball goes beyond this fraction of half-FOV.
    edge_zone_frac: float = 0.72
    # After a pan, leave the ball this far off-center (fraction of half-FOV)
    # in the direction of play — not glued to dead-center.
    comfort_frac: float = 0.30
    # Ball angle smoothing before framing decisions.
    ball_smooth: float = 0.12
    ball_smooth_2: float = 0.18
    # Cap how fast the smoothed ball aim can jump (kills reacquire teleports).
    max_ball_step_rad: float = math.radians(2.2)
    # Pan limits — slow broadcast-like moves.
    max_speed_rad: float = math.radians(0.95)
    max_accel_rad: float = math.radians(0.08)
    # Mild lead only while already panning.
    look_ahead_frames: float = 3.0
    look_ahead_gain: float = 0.18
    max_look_ahead_rad: float = math.radians(4.0)
    max_pitch_rad: float = DEFAULT_MAX_PITCH_RAD
    coast_blend: float = 0.03
    camera_smooth: float = 0.18
    velocity_window: int = 10
    # Backward-compatible name used by older tests.
    dead_zone_rad: float = math.radians(18.0)  # ~half of 50%*36°


def _ema_angles(
    yaws: list[float],
    pitches: list[float],
    alpha: float,
    *,
    max_step_rad: float | None = None,
) -> tuple[list[float], list[float]]:
    if not yaws:
        return [], []
    a = max(0.0, min(1.0, alpha))
    sy = [yaws[0]]
    sp = [pitches[0]]
    for i in range(1, len(yaws)):
        dy = angular_delta(sy[-1], yaws[i]) * a
        dp = (pitches[i] - sp[-1]) * a
        if max_step_rad is not None and max_step_rad > 0:
            dy = max(-max_step_rad, min(max_step_rad, dy))
            dp = max(-max_step_rad, min(max_step_rad, dp))
        sy.append(wrap_angle(sy[-1] + dy))
        sp.append(sp[-1] + dp)
    return sy, sp


def _ball_velocity(
    yaws: list[float],
    pitches: list[float],
    index: int,
    window: int,
) -> tuple[float, float]:
    if index <= 0:
        return 0.0, 0.0
    i0 = max(0, index - max(1, window))
    span = max(1, index - i0)
    return (
        angular_delta(yaws[i0], yaws[index]) / span,
        (pitches[index] - pitches[i0]) / span,
    )


def _limit_step(
    current: float,
    target: float,
    velocity: float,
    max_speed: float,
    max_accel: float,
    wrap: bool,
) -> tuple[float, float]:
    desired = angular_delta(current, target) if wrap else (target - current)
    desired_v = max(-max_speed, min(max_speed, desired))
    delta_v = desired_v - velocity
    delta_v = max(-max_accel, min(max_accel, delta_v))
    new_v = velocity + delta_v
    new_v = max(-max_speed, min(max_speed, new_v))
    new_pos = wrap_angle(current + new_v) if wrap else (current + new_v)
    return new_pos, new_v


def _sign(value: float) -> float:
    if value > 0:
        return 1.0
    if value < 0:
        return -1.0
    return 0.0


def _framing_target(
    cam: float,
    ball: float,
    *,
    safe: float,
    edge: float,
    comfort: float,
    wrap: bool,
) -> tuple[float, bool]:
    """
    Hold while ball is inside the safe zone; when near/past the edge, pan just
    enough so the ball sits at a comfortable off-center position (broadcast style).
    Returns (target_angle, holding).
    """
    err = angular_delta(cam, ball) if wrap else (ball - cam)
    abs_err = abs(err)
    if abs_err <= safe:
        return cam, True
    # Soft start between safe and edge: ease target gradually.
    if abs_err < edge:
        # Blend toward a comfort reframe; still mostly holding bias.
        t = (abs_err - safe) / max(1e-6, edge - safe)
        desired_offset = comfort
        desired = ball - _sign(err) * desired_offset
        alpha = 0.25 + 0.55 * t
        if wrap:
            return slerp_angle(cam, desired, alpha), False
        return cam + (desired - cam) * alpha, False

    # Hard edge: reframe so ball is at comfort offset from center.
    desired = ball - _sign(err) * comfort
    return desired, False


def build_camera_path(
    track: TrackPath,
    config: CameraConfig | None = None,
    *,
    video_mode: str = "equirect",
) -> CameraPath:
    mode = (video_mode or "equirect").lower().strip()
    if mode == "flat":
        return build_flat_camera_path(track, config=config)
    return build_equirect_camera_path(track, config=config)


def build_flat_camera_path(
    track: TrackPath,
    config: CameraConfig | None = None,
) -> CameraPath:
    """Pan a 16:9 window inside a flat cinematic frame (broadcast hold/edge)."""
    from app.services.flat_crop import clamp_crop_center, fit_16x9_crop

    cfg = config or CameraConfig()
    if not track.points:
        raise ValueError("Track path has no points.")

    src_w, src_h = track.frame_width, track.frame_height
    crop_w, crop_h = fit_16x9_crop(src_w, src_h)
    half_w, half_h = crop_w / 2.0, crop_h / 2.0
    safe_x = half_w * cfg.safe_zone_frac
    edge_x = half_w * cfg.edge_zone_frac
    comfort_x = half_w * cfg.comfort_frac
    safe_y = half_h * cfg.safe_zone_frac
    edge_y = half_h * cfg.edge_zone_frac
    comfort_y = half_h * cfg.comfort_frac

    # Pixel-space EMA on ball position (step-capped like equirect aim).
    xs = [p.x for p in track.points]
    ys = [p.y for p in track.points]
    max_step_px = (crop_w / max(1e-6, math.radians(cfg.fov_deg))) * cfg.max_ball_step_rad
    sx = [xs[0]]
    sy = [ys[0]]
    a1 = max(0.0, min(1.0, cfg.ball_smooth))
    for i in range(1, len(xs)):
        dx = (xs[i] - sx[-1]) * a1
        dy = (ys[i] - sy[-1]) * a1
        dx = max(-max_step_px, min(max_step_px, dx))
        dy = max(-max_step_px, min(max_step_px, dy))
        sx.append(sx[-1] + dx)
        sy.append(sy[-1] + dy)
    a2 = max(0.0, min(1.0, cfg.ball_smooth_2))
    smooth_x = [sx[0]]
    smooth_y = [sy[0]]
    for i in range(1, len(sx)):
        dx = (sx[i] - smooth_x[-1]) * a2
        dy = (sy[i] - smooth_y[-1]) * a2
        dx = max(-max_step_px, min(max_step_px, dx))
        dy = max(-max_step_px, min(max_step_px, dy))
        smooth_x.append(smooth_x[-1] + dx)
        smooth_y.append(smooth_y[-1] + dy)

    cam_x, cam_y = clamp_crop_center(
        smooth_x[0], smooth_y[0], crop_w, crop_h, src_w, src_h
    )
    vel_x = 0.0
    vel_y = 0.0
    last_hard_x, last_hard_y = cam_x, cam_y
    raw_cx: list[float] = []
    raw_cy: list[float] = []
    hold_flags: list[bool] = []
    ball_xs: list[float] = []
    ball_ys: list[float] = []

    # Convert pixel pan speed from rad defaults (~deg/frame) into px/frame via crop.
    px_per_rad = crop_w / max(1e-6, math.radians(cfg.fov_deg))
    max_speed = cfg.max_speed_rad * px_per_rad
    max_accel = cfg.max_accel_rad * px_per_rad

    for i, track_point in enumerate(track.points):
        bx, by = smooth_x[i], smooth_y[i]
        coasting = track_point.status in _COASTING
        hard = track_point.status in _HARD_LOCK
        if coasting:
            bx = last_hard_x + (bx - last_hard_x) * cfg.coast_blend
            by = last_hard_y + (by - last_hard_y) * cfg.coast_blend
        elif hard:
            last_hard_x, last_hard_y = bx, by

        target_x, hold_x = _framing_target(
            cam_x, bx, safe=safe_x, edge=edge_x, comfort=comfort_x, wrap=False
        )
        target_y, hold_y = _framing_target(
            cam_y, by, safe=safe_y, edge=edge_y, comfort=comfort_y, wrap=False
        )
        target_x, target_y = clamp_crop_center(
            target_x, target_y, crop_w, crop_h, src_w, src_h
        )
        holding = hold_x and hold_y

        if holding:
            vel_x = vel_y = 0.0
        else:
            speed = max_speed * (0.45 if coasting else 1.0)
            accel = max_accel * (0.45 if coasting else 1.0)
            cam_x, vel_x = _limit_step(cam_x, target_x, vel_x, speed, accel, wrap=False)
            cam_y, vel_y = _limit_step(cam_y, target_y, vel_y, speed, accel, wrap=False)
            cam_x, cam_y = clamp_crop_center(cam_x, cam_y, crop_w, crop_h, src_w, src_h)

        raw_cx.append(cam_x)
        raw_cy.append(cam_y)
        hold_flags.append(holding)
        ball_xs.append(smooth_x[i])
        ball_ys.append(smooth_y[i])

    # Settle
    out_x = [raw_cx[0]]
    out_y = [raw_cy[0]]
    ac = max(0.0, min(1.0, cfg.camera_smooth))
    for i in range(1, len(raw_cx)):
        out_x.append(out_x[-1] + (raw_cx[i] - out_x[-1]) * ac)
        out_y.append(out_y[-1] + (raw_cy[i] - out_y[-1]) * ac)

    points: list[CameraPoint] = []
    for i, track_point in enumerate(track.points):
        cx, cy = clamp_crop_center(out_x[i], out_y[i], crop_w, crop_h, src_w, src_h)
        points.append(
            CameraPoint(
                frame=track_point.frame,
                yaw=0.0,
                pitch=0.0,
                ball_yaw=0.0,
                ball_pitch=0.0,
                in_dead_zone=hold_flags[i],
                crop_cx=cx,
                crop_cy=cy,
            )
        )

    return CameraPath(
        video_id=track.video_id,
        frame_count=len(points),
        fov_deg=cfg.fov_deg,
        points=points,
        video_mode="flat",
        config={
            "mode": "flat_broadcast_crop",
            "crop_w": crop_w,
            "crop_h": crop_h,
            "safe_zone_frac": cfg.safe_zone_frac,
            "edge_zone_frac": cfg.edge_zone_frac,
            "comfort_frac": cfg.comfort_frac,
            "ball_smooth": cfg.ball_smooth,
            "camera_smooth": cfg.camera_smooth,
        },
    )


def build_equirect_camera_path(
    track: TrackPath, config: CameraConfig | None = None
) -> CameraPath:
    cfg = config or CameraConfig()
    if not track.points:
        raise ValueError("Track path has no points.")

    fov = math.radians(cfg.fov_deg)
    half_yaw = fov * 0.5
    # Vertical FOV for 16:9 crop from horizontal FOV.
    half_pitch = math.atan(math.tan(half_yaw) * 9.0 / 16.0)

    # If caller passed a tiny dead_zone for unit tests, treat it as safe zone.
    if cfg.dead_zone_rad < math.radians(12.0):
        safe_yaw = cfg.dead_zone_rad
        edge_yaw = max(safe_yaw * 1.35, safe_yaw + math.radians(1.0))
        comfort_yaw = safe_yaw * 0.5
        safe_pitch = safe_yaw
        edge_pitch = edge_yaw
        comfort_pitch = comfort_yaw
    else:
        safe_yaw = half_yaw * cfg.safe_zone_frac
        edge_yaw = half_yaw * cfg.edge_zone_frac
        comfort_yaw = half_yaw * cfg.comfort_frac
        safe_pitch = half_pitch * cfg.safe_zone_frac
        edge_pitch = half_pitch * cfg.edge_zone_frac
        comfort_pitch = half_pitch * cfg.comfort_frac

    raw_yaw: list[float] = []
    raw_pitch: list[float] = []
    for point in track.points:
        yaw, pitch = pixel_to_yaw_pitch(
            point.x, point.y, track.frame_width, track.frame_height
        )
        raw_yaw.append(yaw)
        raw_pitch.append(clamp_pitch(pitch, cfg.max_pitch_rad))

    pass1_y, pass1_p = _ema_angles(
        raw_yaw, raw_pitch, cfg.ball_smooth, max_step_rad=cfg.max_ball_step_rad
    )
    smooth_yaw, smooth_pitch = _ema_angles(
        pass1_y, pass1_p, cfg.ball_smooth_2, max_step_rad=cfg.max_ball_step_rad
    )

    cam_yaw = smooth_yaw[0]
    cam_pitch = smooth_pitch[0]
    vel_yaw = 0.0
    vel_pitch = 0.0
    last_hard_yaw = cam_yaw
    last_hard_pitch = cam_pitch
    raw_cam_yaw: list[float] = []
    raw_cam_pitch: list[float] = []
    hold_flags: list[bool] = []
    ball_yaws: list[float] = []
    ball_pitches: list[float] = []

    for i, track_point in enumerate(track.points):
        by, bp = smooth_yaw[i], smooth_pitch[i]
        status = track_point.status
        coasting = status in _COASTING
        hard = status in _HARD_LOCK

        aim_yaw, aim_pitch = by, bp
        if coasting:
            aim_yaw = slerp_angle(last_hard_yaw, by, cfg.coast_blend)
            aim_pitch = last_hard_pitch + (bp - last_hard_pitch) * cfg.coast_blend
        elif hard:
            last_hard_yaw = by
            last_hard_pitch = bp

        target_yaw, hold_yaw = _framing_target(
            cam_yaw,
            aim_yaw,
            safe=safe_yaw,
            edge=edge_yaw,
            comfort=comfort_yaw,
            wrap=True,
        )
        target_pitch, hold_pitch = _framing_target(
            cam_pitch,
            aim_pitch,
            safe=safe_pitch,
            edge=edge_pitch,
            comfort=comfort_pitch,
            wrap=False,
        )
        target_pitch = clamp_pitch(target_pitch, cfg.max_pitch_rad)
        holding = hold_yaw and hold_pitch

        # Mild look-ahead only when already panning on a firm lock.
        if hard and not holding:
            vy, vp = _ball_velocity(smooth_yaw, smooth_pitch, i, cfg.velocity_window)
            lead_yaw = max(
                -cfg.max_look_ahead_rad,
                min(cfg.max_look_ahead_rad, vy * cfg.look_ahead_frames * cfg.look_ahead_gain),
            )
            lead_pitch = max(
                -cfg.max_look_ahead_rad,
                min(cfg.max_look_ahead_rad, vp * cfg.look_ahead_frames * cfg.look_ahead_gain),
            )
            target_yaw = wrap_angle(target_yaw + lead_yaw)
            target_pitch = clamp_pitch(target_pitch + lead_pitch, cfg.max_pitch_rad)

        if holding:
            vel_yaw = 0.0
            vel_pitch = 0.0
        else:
            speed = cfg.max_speed_rad * (0.45 if coasting else 1.0)
            accel = cfg.max_accel_rad * (0.45 if coasting else 1.0)
            cam_yaw, vel_yaw = _limit_step(
                cam_yaw, target_yaw, vel_yaw, speed, accel, wrap=True
            )
            cam_pitch, vel_pitch = _limit_step(
                cam_pitch, target_pitch, vel_pitch, speed, accel, wrap=False
            )
            cam_pitch = clamp_pitch(cam_pitch, cfg.max_pitch_rad)

        raw_cam_yaw.append(cam_yaw)
        raw_cam_pitch.append(cam_pitch)
        hold_flags.append(holding)
        ball_yaws.append(by)
        ball_pitches.append(bp)

    out_yaw, out_pitch = _ema_angles(raw_cam_yaw, raw_cam_pitch, cfg.camera_smooth)

    points: list[CameraPoint] = []
    for i, track_point in enumerate(track.points):
        points.append(
            CameraPoint(
                frame=track_point.frame,
                yaw=out_yaw[i],
                pitch=out_pitch[i],
                ball_yaw=ball_yaws[i],
                ball_pitch=ball_pitches[i],
                in_dead_zone=hold_flags[i],
            )
        )

    return CameraPath(
        video_id=track.video_id,
        frame_count=len(points),
        fov_deg=cfg.fov_deg,
        points=points,
        video_mode="equirect",
        config={
            "mode": "broadcast_frame",
            "fov_deg": cfg.fov_deg,
            "safe_zone_frac": cfg.safe_zone_frac,
            "edge_zone_frac": cfg.edge_zone_frac,
            "comfort_frac": cfg.comfort_frac,
            "ball_smooth": cfg.ball_smooth,
            "max_speed_deg": math.degrees(cfg.max_speed_rad),
            "max_accel_deg": math.degrees(cfg.max_accel_rad),
            "camera_smooth": cfg.camera_smooth,
        },
    )
