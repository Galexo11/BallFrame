from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None


class DependencyStatus(BaseModel):
    name: str
    available: bool
    version: str | None = None
    message: str | None = None


class HealthResponse(BaseModel):
    status: str
    ready: bool
    dependencies: list[DependencyStatus]


class VideoMetadata(BaseModel):
    video_id: str
    filename: str
    width: int
    height: int
    duration_seconds: float
    frame_rate: float
    frame_count: int
    has_audio: bool
    codec: str | None = None
    file_size_bytes: int
    preview_frame_url: str | None = None
    content_sha256: str | None = None
    # equirect = 360° sphere; flat = cinematic / normal camera (e.g. 2.35:1)
    video_mode: str = "equirect"


class VideoLibraryItem(BaseModel):
    video_id: str
    filename: str
    width: int
    height: int
    duration_seconds: float
    file_size_bytes: int
    content_sha256: str | None = None
    video_mode: str = "equirect"
    has_ball_seed: bool = False
    has_track: bool = False
    has_camera_path: bool = False
    updated_at: float | None = None


class VideoModeBody(BaseModel):
    video_mode: str = Field(..., description="equirect | flat")


class VideoUploadResponse(BaseModel):
    video_id: str
    filename: str = Field(..., description="Stored original filename")
    metadata: VideoMetadata
    reused: bool = False
    message: str | None = None


class BallSelectRequest(BaseModel):
    x: float = Field(..., description="Click X in source-frame pixels")
    y: float = Field(..., description="Click Y in source-frame pixels")
    frame_index: int = Field(0, ge=0, description="Frame used for selection")


class BallSeed(BaseModel):
    video_id: str
    frame_index: int
    frame_width: int
    frame_height: int
    click_x: float
    click_y: float
    cx: float
    cy: float
    bbox: list[float] = Field(..., min_length=4, max_length=4)
    confidence: float
    class_name: str
    source: str
    device: str
    candidate_count: int = 0
    message: str | None = None


class TrackPoint(BaseModel):
    frame: int
    x: float
    y: float
    confidence: float
    status: str
    bbox: list[float] | None = None


class TrackPath(BaseModel):
    video_id: str
    frame_width: int
    frame_height: int
    frame_count: int
    detect_interval: int
    points: list[TrackPoint]
    low_confidence_ranges: list[list[int]] = Field(default_factory=list)


class TrackStartResponse(BaseModel):
    job_id: str
    video_id: str
    status: str


class JobStatus(BaseModel):
    id: str
    video_id: str
    type: str
    status: str
    progress: float = Field(..., ge=0.0, le=1.0)
    message: str = ""
    error: str | None = None
    result: dict | None = None
    created_at: str
    updated_at: str


class CameraPoint(BaseModel):
    frame: int
    yaw: float
    pitch: float
    ball_yaw: float
    ball_pitch: float
    in_dead_zone: bool = False
    # Flat-mode 16:9 crop center in source pixels (unused for equirect).
    crop_cx: float | None = None
    crop_cy: float | None = None


class CameraPath(BaseModel):
    video_id: str
    frame_count: int
    fov_deg: float = 90.0
    points: list[CameraPoint]
    config: dict = Field(default_factory=dict)
    video_mode: str = "equirect"


class YouTubeMetadata(BaseModel):
    title: str | None = None
    description: str | None = None
    match_date: str | None = None
    team_home: str | None = None
    team_away: str | None = None
    competition: str | None = None


class RenderRequestBody(BaseModel):
    resolution: str = Field(
        "1920x1080",
        description="1280x720 | 1920x1080 | 2560x1440 | 3840x2160",
    )
    quality: str = Field("balanced", description="fast | balanced | higher")
    mode: str = Field("export", description="preview | export")


class RenderStartResponse(BaseModel):
    job_id: str
    video_id: str
    status: str
    estimated_output_bytes: int | None = None


class ExportInfo(BaseModel):
    export_id: str
    video_id: str
    mode: str
    resolution: str
    quality: str
    file_size_bytes: int
    frame_count: int
    fps: float
    has_audio: bool
    download_url: str
    duration_seconds: float | None = None
    youtube_metadata_url: str | None = None
