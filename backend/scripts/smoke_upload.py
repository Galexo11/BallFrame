"""Quick Phase 1 smoke test against a running API."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "temp" / "sample_phase1.mp4"
BASE = "http://127.0.0.1:8000"


def main() -> int:
    if not SAMPLE.exists():
        print(f"Missing sample video: {SAMPLE}", file=sys.stderr)
        return 1

    with httpx.Client(base_url=BASE, timeout=60.0) as client:
        health = client.get("/api/health")
        health.raise_for_status()
        print("HEALTH", health.json())

        with SAMPLE.open("rb") as fh:
            response = client.post(
                "/api/videos",
                files={"file": ("sample_phase1.mp4", fh, "video/mp4")},
            )
        print("UPLOAD_STATUS", response.status_code)
        response.raise_for_status()
        payload = response.json()
        print("UPLOAD", json.dumps(payload, indent=2))

        video_id = payload["video_id"]
        meta = client.get(f"/api/videos/{video_id}/metadata")
        meta.raise_for_status()
        preview = client.get(f"/api/videos/{video_id}/preview")
        preview.raise_for_status()
        print("PREVIEW_BYTES", len(preview.content), preview.headers.get("content-type"))

    print("SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
