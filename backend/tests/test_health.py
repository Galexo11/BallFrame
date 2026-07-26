from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert "ready" in data
    assert isinstance(data["dependencies"], list)
    names = {dep["name"] for dep in data["dependencies"]}
    assert {"fastapi", "opencv", "numpy", "ultralytics", "torch", "ffmpeg"} <= names
