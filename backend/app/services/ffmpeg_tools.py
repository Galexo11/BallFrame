"""Locate FFmpeg/ffprobe and run encoding helpers."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.config import PROJECT_ROOT

LOCAL_FFMPEG = PROJECT_ROOT / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"
LOCAL_FFPROBE = PROJECT_ROOT / "tools" / "ffmpeg" / "bin" / "ffprobe.exe"


class FFmpegNotFoundError(RuntimeError):
    """Raised when no usable ffmpeg binary is available."""


def find_ffmpeg() -> str:
    if LOCAL_FFMPEG.exists():
        return str(LOCAL_FFMPEG.resolve())
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise FFmpegNotFoundError(
            "FFmpeg not found. Place binaries in tools/ffmpeg/bin, add FFmpeg to PATH, "
            "or pip install imageio-ffmpeg."
        ) from exc


def find_ffprobe() -> str | None:
    if LOCAL_FFPROBE.exists():
        return str(LOCAL_FFPROBE.resolve())
    return shutil.which("ffprobe")


def run_ffmpeg(args: list[str], timeout: int | None = None) -> None:
    ffmpeg = find_ffmpeg()
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", *args]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"FFmpeg failed ({result.returncode}): {detail or 'unknown error'}")
