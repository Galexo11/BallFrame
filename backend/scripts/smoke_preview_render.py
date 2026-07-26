"""Phase 5 smoke: track → render 720p preview → verify MP4 exists."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "temp" / "sample_phase5.mp4"
BASE = "http://127.0.0.1:8000"


def write_sample() -> tuple[int, int]:
    width, height, fps, n = 640, 360, 10, 16
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(SAMPLE), fourcc, fps, (width, height))
    start_x, cy, radius = 220, 180, 16
    for i in range(n):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:] = (40, 110, 40)
        cx = start_x + i * 12
        cv2.circle(frame, (cx, cy), radius, (245, 245, 245), -1)
        cv2.circle(frame, (cx, cy), radius, (20, 20, 20), 2)
        out.write(frame)
    out.release()
    return start_x, cy


def wait_job(client: httpx.Client, job_id: str) -> dict:
    payload = {}
    for _ in range(900):
        payload = client.get(f"/api/jobs/{job_id}").json()
        if payload["status"] in {"completed", "failed", "cancelled"}:
            return payload
        time.sleep(0.25)
    return payload


def main() -> int:
    cx, cy = write_sample()
    with httpx.Client(base_url=BASE, timeout=600.0) as client:
        with SAMPLE.open("rb") as fh:
            video_id = client.post(
                "/api/videos",
                files={"file": ("sample_phase5.mp4", fh, "video/mp4")},
            ).json()["video_id"]
        client.post(
            f"/api/videos/{video_id}/select-ball",
            json={"x": float(cx), "y": float(cy), "frame_index": 0},
        ).raise_for_status()
        track_job = client.post(f"/api/videos/{video_id}/track").json()["job_id"]
        track = wait_job(client, track_job)
        assert track["status"] == "completed", track

        render = client.post(
            f"/api/videos/{video_id}/render",
            json={"resolution": "1280x720", "quality": "fast", "mode": "preview"},
        )
        render.raise_for_status()
        body = render.json()
        print("EST_BYTES", body.get("estimated_output_bytes"))
        job = wait_job(client, body["job_id"])
        print("RENDER", job["status"], job.get("message"), job.get("error"))
        assert job["status"] == "completed", job
        export_id = job["result"]["export_id"]
        mp4 = client.get(f"/api/exports/{export_id}")
        mp4.raise_for_status()
        assert mp4.headers.get("content-type", "").startswith("video/")
        assert len(mp4.content) > 1000
        print("EXPORT_ID", export_id, "BYTES", len(mp4.content))
        print("SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
