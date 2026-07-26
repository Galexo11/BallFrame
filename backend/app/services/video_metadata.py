"""Extract video metadata using ffprobe when available, OpenCV as fallback."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import cv2

from app.models import VideoMetadata
from app.services.ffmpeg_tools import find_ffprobe


class MetadataError(Exception):
    """Raised when video metadata cannot be extracted."""


def _probe_json(path: Path) -> dict | None:
    ffprobe = find_ffprobe()
    if ffprobe is None:
        return None
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if result.returncode != 0:
            return None
        return json.loads(result.stdout)
    except Exception:
        return None


def _parse_frame_rate(rate: str | None) -> float:
    if not rate or rate == "0/0":
        return 0.0
    if "/" in rate:
        num_s, den_s = rate.split("/", 1)
        num, den = float(num_s), float(den_s)
        return num / den if den else 0.0
    return float(rate)


def _from_ffprobe(path: Path, video_id: str, original_filename: str) -> VideoMetadata | None:
    data = _probe_json(path)
    if not data:
        return None

    streams = data.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        return None

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    frame_rate = _parse_frame_rate(
        video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
    )
    duration = float(
        video_stream.get("duration")
        or (data.get("format") or {}).get("duration")
        or 0.0
    )
    nb_frames = video_stream.get("nb_frames")
    if nb_frames is not None:
        frame_count = int(nb_frames)
    elif duration > 0 and frame_rate > 0:
        frame_count = int(round(duration * frame_rate))
    else:
        frame_count = 0

    if width <= 0 or height <= 0:
        return None

    return VideoMetadata(
        video_id=video_id,
        filename=original_filename,
        width=width,
        height=height,
        duration_seconds=duration,
        frame_rate=round(frame_rate, 3),
        frame_count=frame_count,
        has_audio=audio_stream is not None,
        codec=video_stream.get("codec_name"),
        file_size_bytes=path.stat().st_size,
        preview_frame_url=f"/api/videos/{video_id}/preview",
    )


def _from_opencv(path: Path, video_id: str, original_filename: str) -> VideoMetadata:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise MetadataError("Unable to open video file. Ensure it is a valid MP4.")

    try:
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        frame_rate = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = (frame_count / frame_rate) if frame_rate > 0 else 0.0

        if width <= 0 or height <= 0:
            raise MetadataError("Video has invalid resolution.")

        # OpenCV cannot reliably detect audio; mark unknown as False for MVP honesty
        return VideoMetadata(
            video_id=video_id,
            filename=original_filename,
            width=width,
            height=height,
            duration_seconds=round(duration, 3),
            frame_rate=round(frame_rate, 3),
            frame_count=frame_count,
            has_audio=False,
            codec=None,
            file_size_bytes=path.stat().st_size,
            preview_frame_url=f"/api/videos/{video_id}/preview",
        )
    finally:
        capture.release()


def extract_metadata(path: Path, video_id: str, original_filename: str) -> VideoMetadata:
    metadata = _from_ffprobe(path, video_id, original_filename)
    if metadata is not None:
        return metadata
    return _from_opencv(path, video_id, original_filename)


def extract_preview_jpeg(path: Path) -> bytes:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise MetadataError("Unable to open video for preview frame.")
    try:
        ok, frame = capture.read()
        if not ok or frame is None:
            raise MetadataError("Unable to read a preview frame from the video.")
        ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ok:
            raise MetadataError("Failed to encode preview frame.")
        return encoded.tobytes()
    finally:
        capture.release()
