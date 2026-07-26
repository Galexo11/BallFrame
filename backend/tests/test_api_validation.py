from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_reject_non_mp4_upload() -> None:
    response = client.post(
        "/api/videos",
        files={"file": ("clip.txt", b"not a video", "text/plain")},
    )
    assert response.status_code == 400
    assert "MP4" in response.json()["detail"]


def test_reject_invalid_mp4_magic() -> None:
    response = client.post(
        "/api/videos",
        files={"file": ("fake.mp4", b"0000xxxxnotmp4", "video/mp4")},
    )
    assert response.status_code == 400
    assert "ftyp" in response.json()["detail"].lower()


def test_track_requires_ball_seed() -> None:
    # Valid-looking id format, but no upload/seed stored.
    response = client.post(f"/api/videos/{'a' * 32}/track")
    assert response.status_code == 404
    assert "ball" in response.json()["detail"].lower() or "not found" in response.json()["detail"].lower()


def test_render_requires_camera_path() -> None:
    response = client.post(
        f"/api/videos/{'b' * 32}/render",
        json={"resolution": "1280x720", "quality": "fast", "mode": "preview"},
    )
    assert response.status_code == 404


def test_invalid_job_id() -> None:
    response = client.get("/api/jobs/doesnotexist")
    assert response.status_code == 404
