from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.models import VideoMetadata
from app.services.storage import save_metadata, video_dir

client = TestClient(app)


def test_list_videos_includes_saved_upload(tmp_path: Path, monkeypatch) -> None:
    from app import config
    from app.services import storage

    monkeypatch.setattr(config, "UPLOADS_DIR", tmp_path)
    monkeypatch.setattr(storage, "UPLOADS_DIR", tmp_path)

    video_id = "a" * 32
    directory = video_dir(video_id)
    # Minimal ftyp-looking stub is not needed for list — only metadata + source file.
    (directory / "source.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom")
    save_metadata(
        VideoMetadata(
            video_id=video_id,
            filename="match.mp4",
            width=1920,
            height=1080,
            duration_seconds=12.0,
            frame_rate=30.0,
            frame_count=360,
            has_audio=True,
            codec="h264",
            file_size_bytes=8,
            preview_frame_url=f"/api/videos/{video_id}/preview",
            content_sha256="abc",
        )
    )

    response = client.get("/api/videos")
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1
    assert items[0]["filename"] == "match.mp4"
    assert items[0]["video_id"] == video_id
