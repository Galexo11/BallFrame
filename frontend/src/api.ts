import type {
  BallSeed,
  CameraPath,
  HealthResponse,
  JobStatus,
  RenderQuality,
  RenderResolution,
  RenderStartResponse,
  TrackPath,
  TrackStartResponse,
  VideoMetadata,
  VideoUploadResponse,
  YouTubeMetadata,
} from './types'

async function readError(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: string | { msg?: string }[] }
    if (typeof data.detail === 'string') return data.detail
    if (Array.isArray(data.detail)) {
      return data.detail.map((item) => item.msg ?? JSON.stringify(item)).join('; ')
    }
    return response.statusText || 'Request failed'
  } catch {
    return response.statusText || 'Request failed'
  }
}

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch('/api/health')
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<HealthResponse>
}

export async function uploadVideo(file: File): Promise<VideoUploadResponse> {
  const body = new FormData()
  body.append('file', file)
  const response = await fetch('/api/videos', {
    method: 'POST',
    body,
  })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<VideoUploadResponse>
}

export async function fetchMetadata(videoId: string): Promise<VideoMetadata> {
  const response = await fetch(`/api/videos/${videoId}/metadata`)
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<VideoMetadata>
}

export async function selectBall(
  videoId: string,
  x: number,
  y: number,
  frameIndex = 0,
): Promise<BallSeed> {
  const response = await fetch(`/api/videos/${videoId}/select-ball`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ x, y, frame_index: frameIndex }),
  })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<BallSeed>
}

export function previewUrl(videoId: string): string {
  return `/api/videos/${videoId}/preview`
}

export async function startTracking(videoId: string): Promise<TrackStartResponse> {
  const response = await fetch(`/api/videos/${videoId}/track`, { method: 'POST' })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<TrackStartResponse>
}

export async function fetchJob(jobId: string): Promise<JobStatus> {
  const response = await fetch(`/api/jobs/${jobId}`)
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<JobStatus>
}

export async function cancelJob(jobId: string): Promise<JobStatus> {
  const response = await fetch(`/api/jobs/${jobId}/cancel`, { method: 'POST' })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<JobStatus>
}

export async function fetchTrackPath(videoId: string): Promise<TrackPath> {
  const response = await fetch(`/api/videos/${videoId}/track`)
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<TrackPath>
}

export async function fetchCameraPath(videoId: string): Promise<CameraPath> {
  const response = await fetch(`/api/videos/${videoId}/camera-path`)
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<CameraPath>
}

export async function rebuildCameraPath(videoId: string): Promise<CameraPath> {
  const response = await fetch(`/api/videos/${videoId}/camera-path`, { method: 'POST' })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<CameraPath>
}

export async function startRender(
  videoId: string,
  resolution: RenderResolution,
  quality: RenderQuality,
  mode: 'preview' | 'export' = 'preview',
): Promise<RenderStartResponse> {
  const response = await fetch(`/api/videos/${videoId}/render`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ resolution, quality, mode }),
  })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<RenderStartResponse>
}

export function exportDownloadUrl(exportId: string): string {
  return `/api/exports/${exportId}`
}

export function exportYoutubeMetadataUrl(exportId: string): string {
  return `/api/exports/${exportId}/youtube-metadata`
}

export async function saveYoutubeMetadata(
  videoId: string,
  metadata: YouTubeMetadata,
): Promise<YouTubeMetadata> {
  const response = await fetch(`/api/videos/${videoId}/youtube-metadata`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(metadata),
  })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<YouTubeMetadata>
}

export async function fetchYoutubeMetadata(videoId: string): Promise<YouTubeMetadata> {
  const response = await fetch(`/api/videos/${videoId}/youtube-metadata`)
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<YouTubeMetadata>
}
