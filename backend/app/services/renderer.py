"""Render a 16:9 YouTube preview/export from camera path + source video."""

from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2

from app.config import TEMP_DIR
from app.models import CameraPath, ExportInfo, VideoMetadata, YouTubeMetadata
from app.services.ffmpeg_tools import FFmpegNotFoundError, find_ffmpeg, find_ffprobe, run_ffmpeg
from app.services.flat_crop import crop_flat_frame
from app.services.perspective import render_perspective_frame

ProgressCallback = Callable[[int, int, str], None]
CancelCallback = Callable[[], bool]

QUALITY_PRESETS = {
    "fast": {"preset": "veryfast", "crf": "28", "audio_bitrate": "128k"},
    "balanced": {"preset": "medium", "crf": "20", "audio_bitrate": "192k"},
    "higher": {"preset": "slow", "crf": "18", "audio_bitrate": "192k"},
}

RESOLUTIONS = {
    "1280x720": (1280, 720),
    "1920x1080": (1920, 1080),
    "2560x1440": (2560, 1440),
    "3840x2160": (3840, 2160),
}


@dataclass(frozen=True)
class RenderRequest:
    resolution: str = "1280x720"
    quality: str = "balanced"
    mode: str = "preview"  # preview | export


def estimate_output_bytes(
    duration_seconds: float,
    resolution: str,
    quality: str,
) -> int:
    """Rough size estimate for UI (bits/pixel heuristics)."""
    width, height = RESOLUTIONS.get(resolution, (1280, 720))
    crf = int(QUALITY_PRESETS.get(quality, QUALITY_PRESETS["balanced"])["crf"])
    bpp = max(0.04, 0.18 - (crf - 18) * 0.01)
    video_bits = duration_seconds * width * height * bpp
    audio_bits = duration_seconds * 192_000
    return int((video_bits + audio_bits) / 8)


def probe_has_audio(source: Path) -> bool:
    """Prefer ffprobe; fall back to False when unavailable."""
    ffprobe = find_ffprobe()
    if ffprobe is None:
        return False
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-select_streams",
                "a",
                "-show_entries",
                "stream=index",
                "-of",
                "csv=p=0",
                str(source),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return bool(result.stdout.strip())
    except Exception:
        return False


def _cleanup_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def render_video(
    source: Path,
    camera: CameraPath,
    metadata: VideoMetadata,
    output: Path,
    request: RenderRequest,
    on_progress: ProgressCallback | None = None,
    should_cancel: CancelCallback | None = None,
    youtube_metadata: YouTubeMetadata | None = None,
) -> ExportInfo:
    if request.resolution not in RESOLUTIONS:
        raise ValueError(f"Unsupported resolution: {request.resolution}")
    if request.quality not in QUALITY_PRESETS:
        raise ValueError(f"Unsupported quality: {request.quality}")

    out_w, out_h = RESOLUTIONS[request.resolution]
    preset = QUALITY_PRESETS[request.quality]
    fps = metadata.frame_rate if metadata.frame_rate > 0 else 30.0
    fov = camera.fov_deg if camera.fov_deg > 0 else 90.0
    flat_mode = (
        (camera.video_mode or "").lower() == "flat"
        or (metadata.video_mode or "").lower() == "flat"
        or str(camera.config.get("mode", "")).startswith("flat")
    )
    has_audio = probe_has_audio(source) or metadata.has_audio

    try:
        ffmpeg = find_ffmpeg()
    except FFmpegNotFoundError:
        raise

    output.parent.mkdir(parents=True, exist_ok=True)
    work_dir = TEMP_DIR / f"render_{output.stem}"
    _cleanup_dir(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    temp_video = work_dir / "video_only.mp4"

    if output.exists():
        output.unlink()

    encode_cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{out_w}x{out_h}",
        "-r",
        f"{fps:.6f}",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        preset["preset"],
        "-crf",
        preset["crf"],
        "-fps_mode",
        "cfr",
        "-r",
        f"{fps:.6f}",
        "-movflags",
        "+faststart",
        str(temp_video),
    ]

    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        _cleanup_dir(work_dir)
        raise ValueError("Unable to open source video for rendering.")

    proc = subprocess.Popen(
        encode_cmd,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None

    frames_written = 0
    total = min(len(camera.points), metadata.frame_count or len(camera.points))
    try:
        for idx in range(total):
            if should_cancel and should_cancel():
                raise RuntimeError("Render cancelled.")

            ok, frame = capture.read()
            if not ok or frame is None:
                break

            point = camera.points[idx]
            if flat_mode:
                cx = point.crop_cx if point.crop_cx is not None else frame.shape[1] / 2.0
                cy = point.crop_cy if point.crop_cy is not None else frame.shape[0] / 2.0
                out_frame = crop_flat_frame(frame, cx, cy, out_w, out_h)
            else:
                out_frame = render_perspective_frame(
                    frame,
                    yaw=point.yaw,
                    pitch=point.pitch,
                    fov_deg=fov,
                    out_width=out_w,
                    out_height=out_h,
                )
            if out_frame.shape[1] != out_w or out_frame.shape[0] != out_h:
                out_frame = cv2.resize(out_frame, (out_w, out_h))

            proc.stdin.write(out_frame.tobytes())
            frames_written += 1
            if on_progress and (idx % 5 == 0 or idx + 1 >= total):
                on_progress(idx + 1, total, "rendering")
    except Exception:
        proc.kill()
        _cleanup_dir(work_dir)
        raise
    finally:
        capture.release()
        try:
            proc.stdin.close()
        except Exception:
            pass
        stderr = ""
        try:
            _, stderr_b = proc.communicate(timeout=180)
            stderr = (stderr_b or b"").decode("utf-8", errors="replace")
        except Exception:
            proc.kill()

    if proc.returncode not in (0, None) and (frames_written == 0 or not temp_video.exists()):
        _cleanup_dir(work_dir)
        raise RuntimeError(f"FFmpeg encode failed: {stderr.strip() or proc.returncode}")

    if frames_written == 0:
        _cleanup_dir(work_dir)
        raise RuntimeError("No frames were rendered.")

    duration = frames_written / fps if fps > 0 else 0.0

    try:
        if has_audio:
            if on_progress:
                on_progress(frames_written, total, "muxing_audio")
            # Trim/pad audio to the exact rendered video duration for sync.
            run_ffmpeg(
                [
                    "-y",
                    "-i",
                    str(temp_video),
                    "-i",
                    str(source),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0?",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    preset["audio_bitrate"],
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-t",
                    f"{duration:.6f}",
                    "-movflags",
                    "+faststart",
                    str(output),
                ]
            )
        else:
            # Encoded with +faststart already.
            shutil.copy2(temp_video, output)
    except Exception:
        output.unlink(missing_ok=True)
        _cleanup_dir(work_dir)
        raise

    _cleanup_dir(work_dir)

    youtube_path: str | None = None
    if youtube_metadata is not None and request.mode == "export":
        meta_file = output.with_name(f"{output.stem}_youtube.json")
        payload = youtube_metadata.model_dump()
        payload["export_id"] = output.stem
        payload["video_id"] = camera.video_id
        payload["resolution"] = request.resolution
        meta_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        # Also a simple .txt for quick copy/paste into YouTube Studio.
        txt_file = output.with_name(f"{output.stem}_youtube.txt")
        txt_file.write_text(
            "\n".join(
                [
                    f"Title: {youtube_metadata.title or ''}",
                    f"Description: {youtube_metadata.description or ''}",
                    f"Match date: {youtube_metadata.match_date or ''}",
                    f"Teams: {youtube_metadata.team_home or ''} vs {youtube_metadata.team_away or ''}",
                    f"Competition: {youtube_metadata.competition or ''}",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        youtube_path = str(meta_file)

    info = ExportInfo(
        export_id=output.stem,
        video_id=camera.video_id,
        mode=request.mode,
        resolution=request.resolution,
        quality=request.quality,
        file_size_bytes=output.stat().st_size,
        frame_count=frames_written,
        fps=fps,
        has_audio=has_audio,
        download_url=f"/api/exports/{output.stem}",
        duration_seconds=round(duration, 3),
        youtube_metadata_url=(
            f"/api/exports/{output.stem}/youtube-metadata" if youtube_path else None
        ),
    )
    output.with_suffix(".json").write_text(info.model_dump_json(indent=2), encoding="utf-8")
    return info


def new_export_id() -> str:
    return uuid.uuid4().hex[:16]


def format_eta_size(bytes_count: int) -> str:
    if bytes_count < 1024**2:
        return f"{bytes_count / 1024:.1f} KB"
    if bytes_count < 1024**3:
        return f"{bytes_count / 1024**2:.1f} MB"
    return f"{bytes_count / 1024**3:.2f} GB"
