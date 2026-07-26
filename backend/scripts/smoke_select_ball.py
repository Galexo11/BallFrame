"""Phase 2 smoke test: upload + select-ball near a drawn circle."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "temp" / "sample_phase2.mp4"
BASE = "http://127.0.0.1:8000"


def write_sample() -> tuple[int, int]:
    width, height, fps, n = 640, 360, 10, 15
    cx, cy, radius = 320, 180, 18
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(SAMPLE), fourcc, fps, (width, height))
    for _ in range(n):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:] = (40, 110, 40)
        cv2.circle(frame, (cx, cy), radius, (245, 245, 245), -1)
        cv2.circle(frame, (cx, cy), radius, (20, 20, 20), 2)
        out.write(frame)
    out.release()
    return cx, cy


def main() -> int:
    cx, cy = write_sample()
    with httpx.Client(base_url=BASE, timeout=180.0) as client:
        with SAMPLE.open("rb") as fh:
            upload = client.post(
                "/api/videos",
                files={"file": ("sample_phase2.mp4", fh, "video/mp4")},
            )
        upload.raise_for_status()
        video_id = upload.json()["video_id"]
        print("UPLOAD", video_id)

        select = client.post(
            f"/api/videos/{video_id}/select-ball",
            json={"x": float(cx), "y": float(cy), "frame_index": 0},
        )
        print("SELECT_STATUS", select.status_code)
        select.raise_for_status()
        seed = select.json()
        print("SEED", json.dumps(seed, indent=2))

        stored = client.get(f"/api/videos/{video_id}/ball-seed")
        stored.raise_for_status()

    assert seed["source"] in {"yolo", "manual"}
    print("SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
