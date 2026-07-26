"""In-memory background jobs for long-running tracking work."""

from __future__ import annotations

import threading
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from app.models import JobStatus


@dataclass
class JobRecord:
    id: str
    video_id: str
    type: str
    status: str = "queued"
    progress: float = 0.0
    message: str = ""
    error: str | None = None
    result: dict[str, Any] | None = None
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    cancel_event: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None

    def touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def to_status(self) -> JobStatus:
        return JobStatus(
            id=self.id,
            video_id=self.video_id,
            type=self.type,
            status=self.status,
            progress=self.progress,
            message=self.message,
            error=self.error,
            result=self.result,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}
        self._lock = threading.Lock()

    def create(self, video_id: str, job_type: str) -> JobRecord:
        job_id = uuid.uuid4().hex
        record = JobRecord(id=job_id, video_id=video_id, type=job_type)
        with self._lock:
            self._jobs[job_id] = record
        return record

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(job_id)

    def request_cancel(self, job_id: str) -> JobRecord | None:
        job = self.get(job_id)
        if job is None:
            return None
        job.cancel_event.set()
        if job.status in {"queued", "running"}:
            job.status = "cancelling"
            job.message = "Cancel requested…"
            job.touch()
        return job

    def start(
        self,
        job: JobRecord,
        worker: Callable[[JobRecord], None],
    ) -> None:
        def _run() -> None:
            job.status = "running"
            job.message = "Starting…"
            job.touch()
            try:
                worker(job)
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    job.message = "Cancelled."
                elif job.status != "failed":
                    job.status = "completed"
                    if not job.message:
                        job.message = "Done."
            except Exception as exc:  # noqa: BLE001 - surface to client
                if job.cancel_event.is_set() or "cancelled" in str(exc).lower():
                    job.status = "cancelled"
                    job.message = "Cancelled."
                    job.error = None
                else:
                    job.status = "failed"
                    job.error = str(exc)
                    job.message = "Failed."
                    traceback.print_exc()
            finally:
                job.touch()

        thread = threading.Thread(target=_run, name=f"job-{job.id}", daemon=True)
        job.thread = thread
        thread.start()


job_manager = JobManager()
