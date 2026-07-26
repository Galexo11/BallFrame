"""Phase 6 smoke: final 1080p export + YouTube metadata sidecar."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "temp" / "sample_phase6.mp4"
BASE = "http://127.0.0.1:8000"


def write_sample() -> tuple[int, int]:
    width, height, fps, n = 640, 360, 10, 12
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(SAMPLE), fourcc, fps, (width, height))
    start_x, cy, radius = 220, 180, 16
    for i in range(n):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:] = (40, 110, 40)
        cx = start_x + i * 10
        cv2.circle(frame, (cx, cy), radius, (245, 245, 245), -1)
        out.write(frame)
    out.release()
    return start_x, cy


def wait_job(client: httpx.Client, job_id: str) -> dict:
    payload: dict = {}
    for _ in range(1200):
        payload = client.get(f"/api/jobs/{job_id}").json()
        if payload["status"] in {"completed", "failed", "cancelled"}:
            return payload
        time.sleep(0.25)
    return payload


def main() -> int:
    cx, cy = write_sample()
    with httpx.Client(base_url=BASE, timeout=900.0) as client:
        with SAMPLE.open("rb") as fh:
            video_id = client.post(
                "/api/videos",
                files={"file": ("sample_phase6.mp4", fh, "video/mp4")},
            ).json()["video_id"]
        client.post(
            f"/api/videos/{video_id}/select-ball",
            json={"x": float(cx), "y": float(cy), "frame_index": 0},
        ).raise_for_status()
        track = wait_job(client, client.post(f"/api/videos/{video_id}/track").json()["job_id"])
        assert track["status"] == "completed", track

        client.put(
            f"/api/videos/{video_id}/youtube-metadata",
            json={
                "title": "Test Match Highlights",
                "description": "BallFrame Phase 6 smoke",
                "match_date": "2026-07-26",
                "team_home": "Home FC",
                "team_away": "Away United",
                "competition": "Friendly",
            },
        ).raise_for_status()

        render = client.post(
            f"/api/videos/{video_id}/render",
            json={"resolution": "1920x1080", "quality": "fast", "mode": "export"},
        )
        render.raise_for_status()
        job = wait_job(client, render.json()["job_id"])
        print("JOB", job["status"], job.get("message"), job.get("error"))
        assert job["status"] == "completed", job
        result = job["result"]
        assert result["resolution"] == "1920x1080"
        assert result["mode"] == "export"
        export_id = result["export_id"]

        mp4 = client.get(f"/api/exports/{export_id}")
        mp4.raise_for_status()
        assert len(mp4.content) > 2000

        yt = client.get(f"/api/exports/{export_id}/youtube-metadata")
        yt.raise_for_status()
        assert b"Test Match Highlights" in yt.content
        print("EXPORT_BYTES", len(mp4.content), "YT_OK")
        print("SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
