"""BallFrame FastAPI application — Phases 1–6 (through final YouTube export)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

from app.config import ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES
from app.models import (
    BallSeed,
    BallSelectRequest,
    CameraPath,
    ErrorResponse,
    ExportInfo,
    HealthResponse,
    JobStatus,
    RenderRequestBody,
    RenderStartResponse,
    TrackPath,
    TrackStartResponse,
    VideoLibraryItem,
    VideoMetadata,
    VideoModeBody,
    VideoUploadResponse,
    YouTubeMetadata,
)
from app.services.ball_detection import detect_ball_near_click
from app.services.ball_tracking import TrackConfig, track_ball
from app.services.camera_path import build_camera_path
from app.services.dependencies import check_dependencies
from app.services.ffmpeg_tools import FFmpegNotFoundError
from app.services.jobs import JobRecord, job_manager
from app.services.renderer import (
    RESOLUTIONS,
    RenderRequest,
    estimate_output_bytes,
    new_export_id,
    render_video,
)
from app.services.storage import (
    export_mp4_path,
    export_youtube_json_path,
    find_export_file,
    find_video_by_sha256,
    list_library_items,
    load_ball_seed,
    load_camera_path,
    load_export_info,
    load_metadata,
    load_track_path,
    load_youtube_metadata,
    new_video_id,
    remove_video_dir,
    sanitize_filename,
    save_ball_seed,
    save_camera_path,
    save_metadata,
    save_track_path,
    save_youtube_metadata,
    video_dir,
    video_path,
)
from app.services.video_metadata import MetadataError, extract_metadata, extract_preview_jpeg

app = FastAPI(
    title="BallFrame API",
    version="0.1.0",
    description="Local-first 360° football video editor (MVP)",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return check_dependencies()


@app.get("/api/videos", response_model=list[VideoLibraryItem])
def list_videos() -> list[VideoLibraryItem]:
    """List local uploads under data/uploads for reopen / dedupe."""
    return list_library_items(ensure_hashes=False)


def _normalize_video_mode(mode: str | None) -> str:
    value = (mode or "equirect").lower().strip()
    if value not in {"equirect", "flat"}:
        raise HTTPException(
            status_code=400,
            detail="video_mode must be 'equirect' (360°) or 'flat' (cinematic).",
        )
    return value


@app.post(
    "/api/videos",
    response_model=VideoUploadResponse,
    responses={400: {"model": ErrorResponse}, 413: {"model": ErrorResponse}},
)
async def upload_video(
    file: UploadFile = File(...),
    video_mode: str = Form("equirect"),
) -> VideoUploadResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")

    # Validate the user-provided extension before sanitizing the basename.
    raw_suffix = Path(file.filename).suffix.lower()
    if raw_suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Only MP4 files are supported. Export equirectangular footage as MP4 first.",
        )

    original_name = sanitize_filename(file.filename)
    if Path(original_name).suffix.lower() not in ALLOWED_EXTENSIONS:
        original_name = f"{Path(original_name).stem or 'video'}.mp4"

    content_type = (file.content_type or "").lower()
    if content_type and content_type not in {
        "video/mp4",
        "application/mp4",
        "application/octet-stream",
        "video/quicktime",
    }:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported content type: {content_type}. Expected video/mp4.",
        )

    video_id = new_video_id()
    destination = video_dir(video_id) / "source.mp4"

    size = 0
    hasher = hashlib.sha256()
    try:
        with destination.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    out.close()
                    remove_video_dir(video_id)
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds maximum upload size of {MAX_UPLOAD_BYTES} bytes.",
                    )
                hasher.update(chunk)
                out.write(chunk)
    except HTTPException:
        raise
    except Exception as exc:
        remove_video_dir(video_id)
        raise HTTPException(status_code=500, detail=f"Failed to store upload: {exc}") from exc
    finally:
        await file.close()

    if size == 0:
        remove_video_dir(video_id)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    # Basic MP4 magic-byte check (ftyp box)
    header = destination.read_bytes()[:12]
    if len(header) < 8 or header[4:8] != b"ftyp":
        remove_video_dir(video_id)
        raise HTTPException(
            status_code=400,
            detail="File does not appear to be a valid MP4 (missing ftyp box).",
        )

    digest = hasher.hexdigest()
    mode = _normalize_video_mode(video_mode)
    existing = find_video_by_sha256(digest, file_size_bytes=size)
    if existing is not None:
        remove_video_dir(video_id)
        if (existing.video_mode or "equirect") != mode:
            existing = existing.model_copy(update={"video_mode": mode})
            save_metadata(existing)
        return VideoUploadResponse(
            video_id=existing.video_id,
            filename=existing.filename,
            metadata=existing,
            reused=True,
            message="Same file already in data/uploads — reusing existing upload.",
        )

    try:
        metadata = extract_metadata(destination, video_id, original_name)
    except MetadataError as exc:
        remove_video_dir(video_id)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        remove_video_dir(video_id)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to read video metadata: {exc}",
        ) from exc

    metadata = metadata.model_copy(
        update={"content_sha256": digest, "video_mode": mode}
    )
    save_metadata(metadata)
    # Persist original display name alongside
    (video_dir(video_id) / "original_filename.txt").write_text(original_name, encoding="utf-8")

    return VideoUploadResponse(
        video_id=video_id,
        filename=original_name,
        metadata=metadata,
        reused=False,
    )


@app.get(
    "/api/videos/{video_id}/metadata",
    response_model=VideoMetadata,
    responses={404: {"model": ErrorResponse}},
)
def get_metadata(video_id: str) -> VideoMetadata:
    try:
        return load_metadata(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(
    "/api/videos/{video_id}/preview",
    responses={404: {"model": ErrorResponse}, 400: {"model": ErrorResponse}},
)
def get_preview_frame(video_id: str) -> Response:
    try:
        path = video_path(video_id)
        jpeg = extract_preview_jpeg(path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MetadataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(content=jpeg, media_type="image/jpeg")


@app.post(
    "/api/videos/{video_id}/select-ball",
    response_model=BallSeed,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def select_ball(video_id: str, body: BallSelectRequest) -> BallSeed:
    try:
        path = video_path(video_id)
        _ = load_metadata(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        result = detect_ball_near_click(
            path,
            click_x=body.x,
            click_y=body.y,
            frame_index=body.frame_index,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                "Ball detection failed. Ensure ultralytics/torch are installed "
                f"and the YOLO model can be downloaded. Details: {exc}"
            ),
        ) from exc

    seed = BallSeed(video_id=video_id, **result)
    save_ball_seed(seed)
    return seed


@app.get(
    "/api/videos/{video_id}/ball-seed",
    response_model=BallSeed,
    responses={404: {"model": ErrorResponse}},
)
def get_ball_seed(video_id: str) -> BallSeed:
    try:
        return load_ball_seed(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _run_track_job(job: JobRecord) -> None:
    seed = load_ball_seed(job.video_id)
    path = video_path(job.video_id)
    meta = load_metadata(job.video_id)
    mode = (meta.video_mode or "equirect").lower()

    def on_progress(current: int, total: int, status: str) -> None:
        job.progress = min(1.0, current / max(1, total))
        job.message = f"Tracking frame {current}/{total} ({status})"
        job.touch()

    track = track_ball(
        path,
        seed,
        config=TrackConfig(equirect_wrap=(mode != "flat")),
        on_progress=on_progress,
        should_cancel=job.cancel_event.is_set,
    )
    if job.cancel_event.is_set():
        raise RuntimeError("Tracking cancelled.")

    save_track_path(track)
    camera = build_camera_path(track, video_mode=mode)
    save_camera_path(camera)
    job.progress = 1.0
    job.result = {
        "video_id": track.video_id,
        "frame_count": track.frame_count,
        "low_confidence_ranges": track.low_confidence_ranges,
        "path_url": f"/api/videos/{track.video_id}/track",
        "camera_path_url": f"/api/videos/{track.video_id}/camera-path",
        "camera_frame_count": camera.frame_count,
    }
    job.message = f"Tracked {track.frame_count} frames; camera path ready."


@app.post(
    "/api/videos/{video_id}/track",
    response_model=TrackStartResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def start_tracking(video_id: str) -> TrackStartResponse:
    try:
        _ = load_metadata(video_id)
        _ = load_ball_seed(video_id)
        _ = video_path(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"{exc}. Select the ball before tracking.",
        ) from exc

    job = job_manager.create(video_id=video_id, job_type="track")
    job_manager.start(job, _run_track_job)
    return TrackStartResponse(job_id=job.id, video_id=video_id, status=job.status)


@app.get(
    "/api/jobs/{job_id}",
    response_model=JobStatus,
    responses={404: {"model": ErrorResponse}},
)
def get_job(job_id: str) -> JobStatus:
    job = job_manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.to_status()


@app.post(
    "/api/jobs/{job_id}/cancel",
    response_model=JobStatus,
    responses={404: {"model": ErrorResponse}},
)
def cancel_job(job_id: str) -> JobStatus:
    job = job_manager.request_cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.to_status()


@app.get(
    "/api/videos/{video_id}/track",
    response_model=TrackPath,
    responses={404: {"model": ErrorResponse}},
)
def get_track_path(video_id: str) -> TrackPath:
    try:
        return load_track_path(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(
    "/api/videos/{video_id}/camera-path",
    response_model=CameraPath,
    responses={404: {"model": ErrorResponse}},
)
def rebuild_camera_path(video_id: str) -> CameraPath:
    try:
        track = load_track_path(video_id)
        meta = load_metadata(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"{exc}. Track the ball before building a camera path.",
        ) from exc

    try:
        camera = build_camera_path(
            track, video_mode=(meta.video_mode or "equirect")
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    save_camera_path(camera)
    return camera


@app.put(
    "/api/videos/{video_id}/mode",
    response_model=VideoMetadata,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def set_video_mode(video_id: str, body: VideoModeBody) -> VideoMetadata:
    mode = _normalize_video_mode(body.video_mode)
    try:
        meta = load_metadata(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    meta = meta.model_copy(update={"video_mode": mode})
    save_metadata(meta)
    return meta


@app.get(
    "/api/videos/{video_id}/camera-path",
    response_model=CameraPath,
    responses={404: {"model": ErrorResponse}},
)
def get_camera_path(video_id: str) -> CameraPath:
    try:
        return load_camera_path(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _run_render_job(job: JobRecord) -> None:
    params = job.result or {}
    resolution = str(params.get("resolution", "1920x1080"))
    quality = str(params.get("quality", "balanced"))
    mode = str(params.get("mode", "export"))
    export_id = str(params.get("export_id"))

    metadata = load_metadata(job.video_id)
    camera = load_camera_path(job.video_id)
    source = video_path(job.video_id)
    output = export_mp4_path(job.video_id, export_id)
    yt_meta = load_youtube_metadata(job.video_id) if mode == "export" else None

    def on_progress(current: int, total: int, status: str) -> None:
        job.progress = min(0.99, current / max(1, total))
        job.message = f"Rendering frame {current}/{total} ({status})"
        job.touch()

    try:
        info = render_video(
            source=source,
            camera=camera,
            metadata=metadata,
            output=output,
            request=RenderRequest(resolution=resolution, quality=quality, mode=mode),
            on_progress=on_progress,
            should_cancel=job.cancel_event.is_set,
            youtube_metadata=yt_meta,
        )
    except FFmpegNotFoundError as exc:
        raise RuntimeError(str(exc)) from exc

    if job.cancel_event.is_set():
        output.unlink(missing_ok=True)
        raise RuntimeError("Render cancelled.")

    job.progress = 1.0
    job.result = info.model_dump()
    label = "Export" if mode == "export" else "Preview"
    job.message = f"{label} ready ({info.resolution}, {info.file_size_bytes} bytes)."


@app.post(
    "/api/videos/{video_id}/render",
    response_model=RenderStartResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def start_render(video_id: str, body: RenderRequestBody) -> RenderStartResponse:
    if body.resolution not in RESOLUTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported resolution. Choose one of: {', '.join(RESOLUTIONS)}",
        )
    if body.quality not in {"fast", "balanced", "higher"}:
        raise HTTPException(status_code=400, detail="quality must be fast, balanced, or higher.")

    mode = body.mode if body.mode in {"preview", "export"} else "export"
    if body.resolution == "1280x720":
        mode = "preview"
    elif body.resolution == "1920x1080":
        mode = "export"

    try:
        metadata = load_metadata(video_id)
        _ = load_camera_path(video_id)
        _ = video_path(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"{exc}. Complete tracking before rendering.",
        ) from exc

    export_id = new_export_id()
    job = job_manager.create(video_id=video_id, job_type="render")
    job.result = {
        "resolution": body.resolution,
        "quality": body.quality,
        "mode": mode,
        "export_id": export_id,
    }
    job_manager.start(job, _run_render_job)

    estimated = estimate_output_bytes(
        metadata.duration_seconds,
        body.resolution,
        body.quality,
    )
    return RenderStartResponse(
        job_id=job.id,
        video_id=video_id,
        status=job.status,
        estimated_output_bytes=estimated,
    )


@app.put(
    "/api/videos/{video_id}/youtube-metadata",
    response_model=YouTubeMetadata,
    responses={404: {"model": ErrorResponse}},
)
def put_youtube_metadata(video_id: str, body: YouTubeMetadata) -> YouTubeMetadata:
    try:
        _ = load_metadata(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    save_youtube_metadata(video_id, body)
    return body


@app.get(
    "/api/videos/{video_id}/youtube-metadata",
    response_model=YouTubeMetadata,
    responses={404: {"model": ErrorResponse}},
)
def get_youtube_metadata(video_id: str) -> YouTubeMetadata:
    try:
        _ = load_metadata(video_id)
        return load_youtube_metadata(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(
    "/api/exports/{export_id}",
    responses={404: {"model": ErrorResponse}},
)
def get_export(export_id: str) -> FileResponse:
    try:
        path = find_export_file(export_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"ballframe_{export_id}.mp4",
    )


@app.get(
    "/api/exports/{export_id}/info",
    response_model=ExportInfo,
    responses={404: {"model": ErrorResponse}},
)
def get_export_info(export_id: str) -> ExportInfo:
    try:
        return load_export_info(export_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(
    "/api/exports/{export_id}/youtube-metadata",
    responses={404: {"model": ErrorResponse}},
)
def get_export_youtube_metadata(export_id: str) -> FileResponse:
    try:
        path = export_youtube_json_path(export_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="No YouTube metadata sidecar for this export.",
        )
    return FileResponse(
        path,
        media_type="application/json",
        filename=f"ballframe_{export_id}_youtube.json",
    )
