"""Phase 4 smoke: track then verify camera path exists and is coherent."""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "temp" / "sample_phase4.mp4"
BASE = "http://127.0.0.1:8000"


def write_sample() -> tuple[int, int]:
    width, height, fps, n = 640, 360, 10, 24
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(SAMPLE), fourcc, fps, (width, height))
    start_x, cy, radius = 200, 180, 16
    for i in range(n):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:] = (40, 110, 40)
        cx = start_x + i * 10
        cv2.circle(frame, (cx, cy), radius, (245, 245, 245), -1)
        cv2.circle(frame, (cx, cy), radius, (20, 20, 20), 2)
        out.write(frame)
    out.release()
    return start_x, cy


def main() -> int:
    cx, cy = write_sample()
    with httpx.Client(base_url=BASE, timeout=300.0) as client:
        with SAMPLE.open("rb") as fh:
            upload = client.post(
                "/api/videos",
                files={"file": ("sample_phase4.mp4", fh, "video/mp4")},
            )
        upload.raise_for_status()
        video_id = upload.json()["video_id"]

        client.post(
            f"/api/videos/{video_id}/select-ball",
            json={"x": float(cx), "y": float(cy), "frame_index": 0},
        ).raise_for_status()

        job_id = client.post(f"/api/videos/{video_id}/track").json()["job_id"]
        for _ in range(600):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.2)
        assert job["status"] == "completed", job

        camera = client.get(f"/api/videos/{video_id}/camera-path")
        camera.raise_for_status()
        data = camera.json()
        assert data["frame_count"] >= 20
        assert abs(data["points"][0]["pitch"]) <= math.radians(70) + 1e-6
        assert data["points"][-1]["yaw"] > data["points"][0]["yaw"]

        rebuilt = client.post(f"/api/videos/{video_id}/camera-path")
        rebuilt.raise_for_status()
        print("FRAMES", data["frame_count"], "YAW0", data["points"][0]["yaw"])
        print("SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
