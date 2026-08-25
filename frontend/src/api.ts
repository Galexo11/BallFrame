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
  VideoLibraryItem,
  VideoMetadata,
  VideoMode,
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

export async function uploadVideo(
  file: File,
  onProgress?: (percent: number) => void,
  videoMode: VideoMode = 'equirect',
): Promise<VideoUploadResponse> {
  const body = new FormData()
  body.append('file', file)
  body.append('video_mode', videoMode)

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/videos')

    xhr.upload.onprogress = (event) => {
      if (!onProgress) return
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)))
      }
    }

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          onProgress?.(100)
          resolve(JSON.parse(xhr.responseText) as VideoUploadResponse)
        } catch {
          reject(new Error('Invalid upload response from server'))
        }
        return
      }
      try {
        const data = JSON.parse(xhr.responseText) as { detail?: string | { msg?: string }[] }
        if (typeof data.detail === 'string') {
          reject(new Error(data.detail))
          return
        }
        if (Array.isArray(data.detail)) {
          reject(
            new Error(data.detail.map((item) => item.msg ?? JSON.stringify(item)).join('; ')),
          )
          return
        }
      } catch {
        // fall through
      }
      reject(new Error(xhr.statusText || `Upload failed (${xhr.status})`))
    }

    xhr.onerror = () => reject(new Error('Upload failed (network error)'))
    xhr.onabort = () => reject(new Error('Upload cancelled'))
    xhr.send(body)
  })
}

export async function fetchVideoLibrary(): Promise<VideoLibraryItem[]> {
  const response = await fetch('/api/videos')
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<VideoLibraryItem[]>
}

export async function fetchMetadata(videoId: string): Promise<VideoMetadata> {
  const response = await fetch(`/api/videos/${videoId}/metadata`)
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<VideoMetadata>
}

export async function setVideoMode(
  videoId: string,
  videoMode: VideoMode,
): Promise<VideoMetadata> {
  const response = await fetch(`/api/videos/${videoId}/mode`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ video_mode: videoMode }),
  })
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<VideoMetadata>
}

export async function fetchBallSeed(videoId: string): Promise<BallSeed> {
  const response = await fetch(`/api/videos/${videoId}/ball-seed`)
  if (!response.ok) {
    throw new Error(await readError(response))
  }
  return response.json() as Promise<BallSeed>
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
