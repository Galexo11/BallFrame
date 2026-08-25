export interface DependencyStatus {
  name: string
  available: boolean
  version: string | null
  message: string | null
}

export interface HealthResponse {
  status: string
  ready: boolean
  dependencies: DependencyStatus[]
}

export interface VideoMetadata {
  video_id: string
  filename: string
  width: number
  height: number
  duration_seconds: number
  frame_rate: number
  frame_count: number
  has_audio: boolean
  codec: string | null
  file_size_bytes: number
  preview_frame_url: string | null
  content_sha256?: string | null
  video_mode?: 'equirect' | 'flat' | string
}

export type VideoMode = 'equirect' | 'flat'

export interface VideoLibraryItem {
  video_id: string
  filename: string
  width: number
  height: number
  duration_seconds: number
  file_size_bytes: number
  content_sha256: string | null
  video_mode?: string
  has_ball_seed: boolean
  has_track: boolean
  has_camera_path: boolean
  updated_at: number | null
}

export interface VideoUploadResponse {
  video_id: string
  filename: string
  metadata: VideoMetadata
  reused?: boolean
  message?: string | null
}

export interface BallSeed {
  video_id: string
  frame_index: number
  frame_width: number
  frame_height: number
  click_x: number
  click_y: number
  cx: number
  cy: number
  bbox: [number, number, number, number] | number[]
  confidence: number
  class_name: string
  source: string
  device: string
  candidate_count: number
  message?: string | null
}

export interface TrackPoint {
  frame: number
  x: number
  y: number
  confidence: number
  status: string
  bbox?: number[] | null
}

export interface TrackPath {
  video_id: string
  frame_width: number
  frame_height: number
  frame_count: number
  detect_interval: number
  points: TrackPoint[]
  low_confidence_ranges: number[][]
}

export interface TrackStartResponse {
  job_id: string
  video_id: string
  status: string
}

export interface JobStatus {
  id: string
  video_id: string
  type: string
  status: string
  progress: number
  message: string
  error: string | null
  result: {
    video_id?: string
    frame_count?: number
    low_confidence_ranges?: number[][]
    path_url?: string
    camera_path_url?: string
    camera_frame_count?: number
    export_id?: string
    resolution?: string
    quality?: string
    mode?: string
    file_size_bytes?: number
    download_url?: string
    has_audio?: boolean
    fps?: number
    duration_seconds?: number
    youtube_metadata_url?: string | null
  } | null
  created_at: string
  updated_at: string
}

export interface CameraPoint {
  frame: number
  yaw: number
  pitch: number
  ball_yaw: number
  ball_pitch: number
  in_dead_zone: boolean
  crop_cx?: number | null
  crop_cy?: number | null
}

export interface CameraPath {
  video_id: string
  frame_count: number
  fov_deg: number
  points: CameraPoint[]
  config: Record<string, number | string>
  video_mode?: string
}

export type RenderQuality = 'fast' | 'balanced' | 'higher'
export type RenderResolution = '1280x720' | '1920x1080' | '2560x1440' | '3840x2160'

export interface RenderStartResponse {
  job_id: string
  video_id: string
  status: string
  estimated_output_bytes: number | null
}

export interface ExportInfo {
  export_id: string
  video_id: string
  mode: string
  resolution: string
  quality: string
  file_size_bytes: number
  frame_count: number
  fps: number
  has_audio: boolean
  download_url: string
  duration_seconds?: number | null
  youtube_metadata_url?: string | null
}

export interface YouTubeMetadata {
  title?: string | null
  description?: string | null
  match_date?: string | null
  team_home?: string | null
  team_away?: string | null
  competition?: string | null
}
