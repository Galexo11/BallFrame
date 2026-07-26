"""Phase 3 smoke test: upload → select-ball → track → fetch path."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "temp" / "sample_phase3.mp4"
BASE = "http://127.0.0.1:8000"


def write_sample() -> tuple[int, int]:
    width, height, fps, n = 640, 360, 10, 30
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(SAMPLE), fourcc, fps, (width, height))
    start_x, cy, radius = 180, 180, 16
    for i in range(n):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:] = (40, 110, 40)
        cx = start_x + i * 8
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
                files={"file": ("sample_phase3.mp4", fh, "video/mp4")},
            )
        upload.raise_for_status()
        video_id = upload.json()["video_id"]
        print("UPLOAD", video_id)

        select = client.post(
            f"/api/videos/{video_id}/select-ball",
            json={"x": float(cx), "y": float(cy), "frame_index": 0},
        )
        select.raise_for_status()
        print("SEED", select.json()["source"])

        start = client.post(f"/api/videos/{video_id}/track")
        start.raise_for_status()
        job_id = start.json()["job_id"]
        print("JOB", job_id)

        status = "queued"
        for _ in range(600):
            job = client.get(f"/api/jobs/{job_id}")
            job.raise_for_status()
            payload = job.json()
            status = payload["status"]
            print(f"  {status} {payload['progress']:.0%} {payload['message']}")
            if status in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.25)

        if status != "completed":
            print("JOB_FAILED", json.dumps(payload, indent=2), file=sys.stderr)
            return 1

        path = client.get(f"/api/videos/{video_id}/track")
        path.raise_for_status()
        track = path.json()
        print("FRAMES", track["frame_count"], "LOW", track["low_confidence_ranges"])
        assert track["frame_count"] >= 20
        assert len(track["points"]) == track["frame_count"]

    print("SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
