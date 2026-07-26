"""Build a smoothed virtual-camera yaw/pitch path from a ball track."""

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


@dataclass(frozen=True)
class CameraConfig:
    # Exponential smoothing on ball angles before camera follow.
    ball_smooth: float = 0.35
    # Angular dead zone (radians) — small ball moves don't move the camera.
    dead_zone_rad: float = math.radians(4.0)
    # Max camera angular speed (rad/frame) and acceleration (rad/frame^2).
    max_speed_rad: float = math.radians(2.5)
    max_accel_rad: float = math.radians(0.35)
    # Look-ahead: place ball slightly ahead of center along motion.
    look_ahead_frames: float = 8.0
    look_ahead_gain: float = 0.55
    max_look_ahead_rad: float = math.radians(12.0)
    # Keep horizon stable / avoid pole distortion.
    max_pitch_rad: float = DEFAULT_MAX_PITCH_RAD
    # While lost/coasting, ease toward last good aim (no random jumps).
    lost_blend: float = 0.08


def _ema_angles(
    yaws: list[float],
    pitches: list[float],
    alpha: float,
) -> tuple[list[float], list[float]]:
    if not yaws:
        return [], []
    sy = [yaws[0]]
    sp = [pitches[0]]
    for i in range(1, len(yaws)):
        sy.append(wrap_angle(sy[-1] + angular_delta(sy[-1], yaws[i]) * alpha))
        sp.append(sp[-1] + (pitches[i] - sp[-1]) * alpha)
    return sy, sp


def _ball_velocity(
    yaws: list[float],
    pitches: list[float],
    index: int,
) -> tuple[float, float]:
    if index <= 0:
        return 0.0, 0.0
    # Use a short window for stabler direction.
    i0 = max(0, index - 3)
    return (
        angular_delta(yaws[i0], yaws[index]) / max(1, index - i0),
        (pitches[index] - pitches[i0]) / max(1, index - i0),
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
    # Desired velocity toward target, capped.
    desired_v = max(-max_speed, min(max_speed, desired))
    delta_v = desired_v - velocity
    delta_v = max(-max_accel, min(max_accel, delta_v))
    new_v = velocity + delta_v
    new_v = max(-max_speed, min(max_speed, new_v))
    new_pos = wrap_angle(current + new_v) if wrap else (current + new_v)
    return new_pos, new_v


def build_camera_path(track: TrackPath, config: CameraConfig | None = None) -> CameraPath:
    cfg = config or CameraConfig()
    if not track.points:
        raise ValueError("Track path has no points.")

    raw_yaw: list[float] = []
    raw_pitch: list[float] = []
    for point in track.points:
        yaw, pitch = pixel_to_yaw_pitch(
            point.x, point.y, track.frame_width, track.frame_height
        )
        raw_yaw.append(yaw)
        raw_pitch.append(clamp_pitch(pitch, cfg.max_pitch_rad))

    smooth_yaw, smooth_pitch = _ema_angles(raw_yaw, raw_pitch, cfg.ball_smooth)

    cam_yaw = smooth_yaw[0]
    cam_pitch = smooth_pitch[0]
    vel_yaw = 0.0
    vel_pitch = 0.0
    points: list[CameraPoint] = []

    for i, track_point in enumerate(track.points):
        by, bp = smooth_yaw[i], smooth_pitch[i]
        vy, vp = _ball_velocity(smooth_yaw, smooth_pitch, i)

        # Look-ahead along ball motion (broadcast-style lead).
        lead_yaw = max(
            -cfg.max_look_ahead_rad,
            min(cfg.max_look_ahead_rad, vy * cfg.look_ahead_frames * cfg.look_ahead_gain),
        )
        lead_pitch = max(
            -cfg.max_look_ahead_rad,
            min(cfg.max_look_ahead_rad, vp * cfg.look_ahead_frames * cfg.look_ahead_gain),
        )
        target_yaw = wrap_angle(by + lead_yaw)
        target_pitch = clamp_pitch(bp + lead_pitch, cfg.max_pitch_rad)

        if track_point.status in {"lost", "coasting"}:
            # Hold near last active-play aim; ease slowly, no jumps.
            target_yaw = slerp_angle(cam_yaw, target_yaw, cfg.lost_blend)
            target_pitch = cam_pitch + (target_pitch - cam_pitch) * cfg.lost_blend

        err_yaw = abs(angular_delta(cam_yaw, target_yaw))
        err_pitch = abs(target_pitch - cam_pitch)
        in_dead_zone = err_yaw < cfg.dead_zone_rad and err_pitch < cfg.dead_zone_rad

        if in_dead_zone:
            # Dampen residual velocity inside the dead zone.
            vel_yaw *= 0.5
            vel_pitch *= 0.5
            cam_yaw = wrap_angle(cam_yaw + vel_yaw)
            cam_pitch = clamp_pitch(cam_pitch + vel_pitch, cfg.max_pitch_rad)
        else:
            cam_yaw, vel_yaw = _limit_step(
                cam_yaw,
                target_yaw,
                vel_yaw,
                cfg.max_speed_rad,
                cfg.max_accel_rad,
                wrap=True,
            )
            cam_pitch, vel_pitch = _limit_step(
                cam_pitch,
                target_pitch,
                vel_pitch,
                cfg.max_speed_rad,
                cfg.max_accel_rad,
                wrap=False,
            )
            cam_pitch = clamp_pitch(cam_pitch, cfg.max_pitch_rad)

        points.append(
            CameraPoint(
                frame=track_point.frame,
                yaw=cam_yaw,
                pitch=cam_pitch,
                ball_yaw=by,
                ball_pitch=bp,
                in_dead_zone=in_dead_zone,
            )
        )

    return CameraPath(
        video_id=track.video_id,
        frame_count=len(points),
        fov_deg=90.0,
        points=points,
        config={
            "ball_smooth": cfg.ball_smooth,
            "dead_zone_deg": math.degrees(cfg.dead_zone_rad),
            "max_speed_deg": math.degrees(cfg.max_speed_rad),
            "max_accel_deg": math.degrees(cfg.max_accel_rad),
            "look_ahead_frames": cfg.look_ahead_frames,
            "max_pitch_deg": math.degrees(cfg.max_pitch_rad),
        },
    )
