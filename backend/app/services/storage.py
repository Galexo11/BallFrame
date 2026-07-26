"""Local temporary file storage helpers."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from app.config import UPLOADS_DIR
from app.models import (
    BallSeed,
    CameraPath,
    ExportInfo,
    TrackPath,
    VideoMetadata,
    YouTubeMetadata,
)

SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def new_video_id() -> str:
    return uuid.uuid4().hex


def sanitize_filename(filename: str) -> str:
    """Sanitize a basename. Does not rewrite non-mp4 extensions (caller validates)."""
    name = Path(filename).name  # strip any path components
    name = SAFE_FILENAME_RE.sub("_", name).strip("._")
    if name in {".", ".."} or not name:
        return "video.mp4"
    return name[:180]


def video_dir(video_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", video_id):
        raise ValueError("Invalid video id")
    path = UPLOADS_DIR / video_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def video_path(video_id: str) -> Path:
    directory = video_dir(video_id)
    # Prefer canonical name if present
    candidate = directory / "source.mp4"
    if candidate.exists():
        return candidate
    mp4s = sorted(directory.glob("*.mp4"))
    if not mp4s:
        raise FileNotFoundError(f"No video found for id {video_id}")
    return mp4s[0]


def metadata_path(video_id: str) -> Path:
    return video_dir(video_id) / "metadata.json"


def save_metadata(metadata: VideoMetadata) -> None:
    path = metadata_path(metadata.video_id)
    path.write_text(metadata.model_dump_json(indent=2), encoding="utf-8")


def load_metadata(video_id: str) -> VideoMetadata:
    path = metadata_path(video_id)
    if not path.exists():
        raise FileNotFoundError(f"Metadata not found for id {video_id}")
    return VideoMetadata.model_validate_json(path.read_text(encoding="utf-8"))


def resolve_under_uploads(path: Path) -> Path:
    """Ensure a resolved path stays inside the uploads directory."""
    resolved = path.resolve()
    uploads_root = UPLOADS_DIR.resolve()
    if not str(resolved).startswith(str(uploads_root)):
        raise ValueError("Path traversal detected")
    return resolved


def ball_seed_path(video_id: str) -> Path:
    return video_dir(video_id) / "ball_seed.json"


def save_ball_seed(seed: BallSeed) -> None:
    path = ball_seed_path(seed.video_id)
    path.write_text(seed.model_dump_json(indent=2), encoding="utf-8")


def load_ball_seed(video_id: str) -> BallSeed:
    path = ball_seed_path(video_id)
    if not path.exists():
        raise FileNotFoundError(f"Ball seed not found for id {video_id}")
    return BallSeed.model_validate_json(path.read_text(encoding="utf-8"))


def track_path_file(video_id: str) -> Path:
    return video_dir(video_id) / "track_path.json"


def save_track_path(path_data: TrackPath) -> None:
    track_path_file(path_data.video_id).write_text(
        path_data.model_dump_json(indent=2),
        encoding="utf-8",
    )


def load_track_path(video_id: str) -> TrackPath:
    path = track_path_file(video_id)
    if not path.exists():
        raise FileNotFoundError(f"Track path not found for id {video_id}")
    return TrackPath.model_validate_json(path.read_text(encoding="utf-8"))


def camera_path_file(video_id: str) -> Path:
    return video_dir(video_id) / "camera_path.json"


def save_camera_path(path_data: CameraPath) -> None:
    camera_path_file(path_data.video_id).write_text(
        path_data.model_dump_json(indent=2),
        encoding="utf-8",
    )


def load_camera_path(video_id: str) -> CameraPath:
    path = camera_path_file(video_id)
    if not path.exists():
        raise FileNotFoundError(f"Camera path not found for id {video_id}")
    return CameraPath.model_validate_json(path.read_text(encoding="utf-8"))


def exports_dir(video_id: str) -> Path:
    path = video_dir(video_id) / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def export_mp4_path(video_id: str, export_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{16}", export_id):
        raise ValueError("Invalid export id")
    return exports_dir(video_id) / f"{export_id}.mp4"


def find_export_file(export_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{16}", export_id):
        raise ValueError("Invalid export id")
    matches = sorted(UPLOADS_DIR.glob(f"*/exports/{export_id}.mp4"))
    if not matches:
        raise FileNotFoundError(f"Export not found: {export_id}")
    return matches[0]


def load_export_info(export_id: str) -> ExportInfo:
    mp4 = find_export_file(export_id)
    meta = mp4.with_suffix(".json")
    if meta.exists():
        return ExportInfo.model_validate_json(meta.read_text(encoding="utf-8"))
    return ExportInfo(
        export_id=export_id,
        video_id=mp4.parent.parent.name,
        mode="preview",
        resolution="unknown",
        quality="unknown",
        file_size_bytes=mp4.stat().st_size,
        frame_count=0,
        fps=0.0,
        has_audio=False,
        download_url=f"/api/exports/{export_id}",
    )


def youtube_metadata_path(video_id: str) -> Path:
    return video_dir(video_id) / "youtube_metadata.json"


def save_youtube_metadata(video_id: str, metadata: YouTubeMetadata) -> None:
    youtube_metadata_path(video_id).write_text(
        metadata.model_dump_json(indent=2),
        encoding="utf-8",
    )


def load_youtube_metadata(video_id: str) -> YouTubeMetadata:
    path = youtube_metadata_path(video_id)
    if not path.exists():
        return YouTubeMetadata()
    return YouTubeMetadata.model_validate_json(path.read_text(encoding="utf-8"))


def export_youtube_json_path(export_id: str) -> Path:
    mp4 = find_export_file(export_id)
    return mp4.with_name(f"{export_id}_youtube.json")
