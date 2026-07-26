import { useEffect, useRef, useState, type ChangeEvent, type MouseEvent } from 'react'
import {
  cancelJob,
  exportDownloadUrl,
  exportYoutubeMetadataUrl,
  fetchCameraPath,
  fetchHealth,
  fetchJob,
  fetchTrackPath,
  fetchYoutubeMetadata,
  previewUrl,
  rebuildCameraPath,
  saveYoutubeMetadata,
  selectBall,
  startRender,
  startTracking,
  uploadVideo,
} from './api'
import type {
  BallSeed,
  CameraPath,
  ExportInfo,
  HealthResponse,
  JobStatus,
  RenderQuality,
  RenderResolution,
  TrackPath,
  VideoMetadata,
  YouTubeMetadata,
} from './types'
import './App.css'

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`
}

function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '—'
  const total = Math.floor(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${m}:${String(s).padStart(2, '0')}`
}

function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [healthError, setHealthError] = useState<string | null>(null)
  const [metadata, setMetadata] = useState<VideoMetadata | null>(null)
  const [ballSeed, setBallSeed] = useState<BallSeed | null>(null)
  const [job, setJob] = useState<JobStatus | null>(null)
  const [trackPath, setTrackPath] = useState<TrackPath | null>(null)
  const [cameraPath, setCameraPath] = useState<CameraPath | null>(null)
  const [exportInfo, setExportInfo] = useState<ExportInfo | null>(null)
  const [resolution, setResolution] = useState<RenderResolution>('1920x1080')
  const [quality, setQuality] = useState<RenderQuality>('balanced')
  const [estimatedBytes, setEstimatedBytes] = useState<number | null>(null)
  const [ytMeta, setYtMeta] = useState<YouTubeMetadata>({
    title: '',
    description: '',
    match_date: '',
    team_home: '',
    team_away: '',
    competition: '',
  })
  const [uploading, setUploading] = useState(false)
  const [detecting, setDetecting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selectedName, setSelectedName] = useState<string | null>(null)
  const previewRef = useRef<HTMLImageElement | null>(null)

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch((err: unknown) => {
        setHealthError(err instanceof Error ? err.message : 'Failed to reach API')
      })
  }, [])

  useEffect(() => {
    if (!job?.id || ['completed', 'failed', 'cancelled'].includes(job.status)) {
      return
    }
    const jobId = job.id
    const timer = window.setInterval(() => {
      void fetchJob(jobId)
        .then(async (next) => {
          setJob(next)
          if (next.status === 'completed' && next.video_id) {
            if (next.type === 'track') {
              try {
                const [path, camera] = await Promise.all([
                  fetchTrackPath(next.video_id),
                  fetchCameraPath(next.video_id),
                ])
                setTrackPath(path)
                setCameraPath(camera)
              } catch (err: unknown) {
                setError(err instanceof Error ? err.message : 'Failed to load track/camera path')
              }
            }
            if (next.type === 'render' && next.result?.export_id) {
              setExportInfo({
                export_id: next.result.export_id,
                video_id: next.video_id,
                mode: next.result.mode ?? 'preview',
                resolution: next.result.resolution ?? resolution,
                quality: next.result.quality ?? quality,
                file_size_bytes: next.result.file_size_bytes ?? 0,
                frame_count: next.result.frame_count ?? 0,
                fps: next.result.fps ?? 0,
                has_audio: Boolean(next.result.has_audio),
                download_url: next.result.download_url ?? exportDownloadUrl(next.result.export_id),
                duration_seconds: next.result.duration_seconds ?? null,
                youtube_metadata_url: next.result.youtube_metadata_url ?? null,
              })
            }
          }
          if (next.status === 'failed' && next.error) {
            setError(next.error)
          }
        })
        .catch((err: unknown) => {
          setError(err instanceof Error ? err.message : 'Failed to poll job')
        })
    }, 500)
    return () => window.clearInterval(timer)
  }, [job?.id, job?.status])

  async function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return

    setSelectedName(file.name)
    setError(null)
    setMetadata(null)
    setBallSeed(null)
    setJob(null)
    setTrackPath(null)
    setCameraPath(null)
    setExportInfo(null)
    setEstimatedBytes(null)
    setUploading(true)

    try {
      if (!file.name.toLowerCase().endsWith('.mp4')) {
        throw new Error('Only MP4 files are supported.')
      }
      const result = await uploadVideo(file)
      setMetadata(result.metadata)
      try {
        const existing = await fetchYoutubeMetadata(result.metadata.video_id)
        setYtMeta({
          title: existing.title ?? '',
          description: existing.description ?? '',
          match_date: existing.match_date ?? '',
          team_home: existing.team_home ?? '',
          team_away: existing.team_away ?? '',
          competition: existing.competition ?? '',
        })
      } catch {
        // optional
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setUploading(false)
      event.target.value = ''
    }
  }

  async function onPreviewClick(event: MouseEvent<HTMLImageElement>) {
    if (!metadata || detecting) return
    const img = previewRef.current
    if (!img || img.naturalWidth === 0 || img.naturalHeight === 0) return

    const rect = img.getBoundingClientRect()
    const scaleX = img.naturalWidth / rect.width
    const scaleY = img.naturalHeight / rect.height
    const x = (event.clientX - rect.left) * scaleX
    const y = (event.clientY - rect.top) * scaleY

    setDetecting(true)
    setError(null)
    setTrackPath(null)
    setCameraPath(null)
    setJob(null)
    try {
      const seed = await selectBall(metadata.video_id, x, y, 0)
      setBallSeed(seed)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ball selection failed')
    } finally {
      setDetecting(false)
    }
  }

  async function onStartTracking() {
    if (!metadata || !ballSeed) return
    setError(null)
    setTrackPath(null)
    setCameraPath(null)
    try {
      const started = await startTracking(metadata.video_id)
      const status = await fetchJob(started.job_id)
      setJob(status)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to start tracking')
    }
  }

  async function onCancelJob() {
    if (!job) return
    if (!['queued', 'running', 'cancelling'].includes(job.status)) return
    try {
      const status = await cancelJob(job.id)
      setJob(status)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to cancel job')
    }
  }

  async function onRebuildCameraPath() {
    if (!metadata) return
    setError(null)
    try {
      const camera = await rebuildCameraPath(metadata.video_id)
      setCameraPath(camera)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to rebuild camera path')
    }
  }

  async function onStartRender(mode: 'preview' | 'export') {
    if (!metadata || !cameraPath) return
    setError(null)
    setExportInfo(null)
    const res: RenderResolution = mode === 'export' ? '1920x1080' : '1280x720'
    setResolution(res)
    try {
      if (mode === 'export') {
        await saveYoutubeMetadata(metadata.video_id, ytMeta)
      }
      const started = await startRender(metadata.video_id, res, quality, mode)
      setEstimatedBytes(started.estimated_output_bytes)
      const status = await fetchJob(started.job_id)
      setJob(status)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to start render')
    }
  }

  function radToDeg(rad: number): string {
    return `${((rad * 180) / Math.PI).toFixed(1)}°`
  }

  const missingDeps =
    health?.dependencies.filter((dep) => !dep.available).map((dep) => dep.name) ?? []
  const yoloReady = !missingDeps.includes('ultralytics') && !missingDeps.includes('torch')
  const jobBusy = Boolean(job && ['queued', 'running', 'cancelling'].includes(job.status))
  const trackingBusy = jobBusy && job?.type === 'track'
  const renderBusy = jobBusy && job?.type === 'render'

  const bboxStyle =
    ballSeed && ballSeed.frame_width > 0 && ballSeed.frame_height > 0
      ? {
          left: `${(ballSeed.bbox[0] / ballSeed.frame_width) * 100}%`,
          top: `${(ballSeed.bbox[1] / ballSeed.frame_height) * 100}%`,
          width: `${((ballSeed.bbox[2] - ballSeed.bbox[0]) / ballSeed.frame_width) * 100}%`,
          height: `${((ballSeed.bbox[3] - ballSeed.bbox[1]) / ballSeed.frame_height) * 100}%`,
        }
      : undefined

  return (
    <div className="app">
      <header className="header">
        <h1>BallFrame</h1>
        <p className="tagline">Local 360° football → YouTube 16:9</p>
      </header>

      <section className="panel">
        <h2>System status</h2>
        {healthError && <p className="error">{healthError}</p>}
        {health && (
          <>
            <p>
              API: <strong>{health.status}</strong>
              {health.ready ? ' (ready for upload)' : ' (not ready)'}
            </p>
            <ul className="deps">
              {health.dependencies.map((dep) => (
                <li key={dep.name} className={dep.available ? 'ok' : 'bad'}>
                  {dep.name}: {dep.available ? 'ok' : 'missing'}
                  {dep.version ? ` — ${dep.version}` : ''}
                  {dep.message ? ` (${dep.message})` : ''}
                </li>
              ))}
            </ul>
            {missingDeps.includes('ffmpeg') || missingDeps.includes('ffprobe') ? (
              <p className="warn">
                FFmpeg/ffprobe missing. Run <code>.\scripts\setup_ffmpeg.ps1</code> from the
                repo root, then restart the API.
              </p>
            ) : null}
            {!yoloReady ? (
              <p className="warn">
                YOLO dependencies missing. Install backend requirements before ball selection.
              </p>
            ) : null}
          </>
        )}
      </section>

      <section className="panel">
        <h2>Upload equirectangular MP4</h2>
        <p className="hint">
          Export from Insta360 (or similar) as equirectangular MP4, then upload here.
        </p>
        <label className="file-label">
          <input
            type="file"
            accept="video/mp4,.mp4"
            onChange={onFileChange}
            disabled={uploading || health?.ready === false}
          />
          {uploading ? 'Uploading…' : 'Choose MP4'}
        </label>
        {selectedName && <p className="hint">Selected: {selectedName}</p>}
        {error && <p className="error">{error}</p>}
      </section>

      {metadata && (
        <section className="panel">
          <h2>Source video</h2>
          <div className="meta-grid">
            <div>
              <dt>Filename</dt>
              <dd>{metadata.filename}</dd>
            </div>
            <div>
              <dt>Resolution</dt>
              <dd>
                {metadata.width} × {metadata.height}
              </dd>
            </div>
            <div>
              <dt>Duration</dt>
              <dd>{formatDuration(metadata.duration_seconds)}</dd>
            </div>
            <div>
              <dt>Frame rate</dt>
              <dd>{metadata.frame_rate} fps</dd>
            </div>
            <div>
              <dt>Frames</dt>
              <dd>{metadata.frame_count}</dd>
            </div>
            <div>
              <dt>Audio</dt>
              <dd>{metadata.has_audio ? 'Yes' : 'No / unknown'}</dd>
            </div>
            <div>
              <dt>Codec</dt>
              <dd>{metadata.codec ?? '—'}</dd>
            </div>
            <div>
              <dt>File size</dt>
              <dd>{formatBytes(metadata.file_size_bytes)}</dd>
            </div>
            <div>
              <dt>Video ID</dt>
              <dd className="mono">{metadata.video_id}</dd>
            </div>
          </div>

          {metadata.preview_frame_url && (
            <div className="preview">
              <h3>Select the ball</h3>
              <p className="hint">
                Click the football on the first frame. Detection uses YOLO near your click
                (manual seed if none found).
              </p>
              <div className={`preview-frame${detecting ? ' busy' : ''}`}>
                <img
                  ref={previewRef}
                  src={previewUrl(metadata.video_id)}
                  alt="First frame preview — click the ball"
                  onClick={onPreviewClick}
                />
                {bboxStyle && <div className="bbox" style={bboxStyle} />}
                {ballSeed && (
                  <div
                    className="click-mark"
                    style={{
                      left: `${(ballSeed.click_x / ballSeed.frame_width) * 100}%`,
                      top: `${(ballSeed.click_y / ballSeed.frame_height) * 100}%`,
                    }}
                  />
                )}
              </div>
              {detecting && <p className="hint">Detecting…</p>}
              {ballSeed && (
                <div className="seed-info">
                  <p>
                    Source: <strong>{ballSeed.source}</strong>
                    {ballSeed.source === 'yolo'
                      ? ` (${(ballSeed.confidence * 100).toFixed(0)}% conf, ${ballSeed.device})`
                      : ''}
                  </p>
                  <p>
                    Center: ({ballSeed.cx.toFixed(1)}, {ballSeed.cy.toFixed(1)}) · candidates:{' '}
                    {ballSeed.candidate_count}
                  </p>
                  {ballSeed.message && <p className="warn">{ballSeed.message}</p>}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {ballSeed && (
        <section className="panel">
          <h2>Track ball</h2>
          <p className="hint">
            Runs periodic YOLO detection with Kalman prediction between frames. Path is stored
            separately for later rendering.
          </p>
          <div className="actions">
            <button
              type="button"
              className="primary-btn"
              onClick={() => void onStartTracking()}
              disabled={jobBusy}
            >
              {trackingBusy ? 'Tracking…' : 'Start tracking'}
            </button>
            <button
              type="button"
              className="secondary-btn"
              onClick={() => void onCancelJob()}
              disabled={!trackingBusy}
            >
              Cancel
            </button>
          </div>
          {job && job.type === 'track' && (
            <div className="job-status">
              <p>
                Status: <strong>{job.status}</strong>
                {job.message ? ` — ${job.message}` : ''}
              </p>
              <div className="progress">
                <div className="progress-bar" style={{ width: `${job.progress * 100}%` }} />
              </div>
              <p className="hint">{(job.progress * 100).toFixed(0)}%</p>
            </div>
          )}
          {trackPath && (
            <div className="seed-info">
              <p>
                Path saved: <strong>{trackPath.frame_count}</strong> frames · detect every{' '}
                {trackPath.detect_interval}
              </p>
              <p>
                Low-confidence ranges:{' '}
                {trackPath.low_confidence_ranges.length === 0
                  ? 'none'
                  : trackPath.low_confidence_ranges
                      .map(([a, b]) => `${a}–${b}`)
                      .join(', ')}
              </p>
            </div>
          )}
        </section>
      )}

      {trackPath && (
        <section className="panel">
          <h2>Camera path</h2>
          <p className="hint">
            Converts the ball track to a smoothed yaw/pitch camera path (dead zone, speed
            limits, look-ahead). Used by preview/export rendering next.
          </p>
          <div className="actions">
            <button
              type="button"
              className="secondary-btn"
              onClick={() => void onRebuildCameraPath()}
              disabled={jobBusy}
            >
              Rebuild camera path
            </button>
          </div>
          {cameraPath && (
            <div className="seed-info">
              <p>
                Frames: <strong>{cameraPath.frame_count}</strong> · FOV {cameraPath.fov_deg}°
              </p>
              <p>
                Start yaw/pitch: {radToDeg(cameraPath.points[0].yaw)} /{' '}
                {radToDeg(cameraPath.points[0].pitch)}
              </p>
              <p>
                End yaw/pitch:{' '}
                {radToDeg(cameraPath.points[cameraPath.points.length - 1].yaw)} /{' '}
                {radToDeg(cameraPath.points[cameraPath.points.length - 1].pitch)}
              </p>
              <p>
                Dead-zone frames:{' '}
                {cameraPath.points.filter((p) => p.in_dead_zone).length}
              </p>
            </div>
          )}
        </section>
      )}

      {cameraPath && (
        <section className="panel">
          <h2>Render & YouTube export</h2>
          <p className="hint">
            Preview at 1280×720, or final YouTube-ready 1920×1080 (H.264 High / AAC 48 kHz /
            yuv420p / faststart). Original audio is remuxed to match the rendered duration.
          </p>
          <div className="form-row">
            <label>
              Output resolution
              <select
                value={resolution}
                onChange={(e) => setResolution(e.target.value as RenderResolution)}
                disabled={jobBusy}
              >
                <option value="1280x720">YouTube preview — 1280×720</option>
                <option value="1920x1080">YouTube 1080p — 1920×1080</option>
              </select>
            </label>
            <label>
              Processing quality
              <select
                value={quality}
                onChange={(e) => setQuality(e.target.value as RenderQuality)}
                disabled={jobBusy}
              >
                <option value="fast">Fast</option>
                <option value="balanced">Balanced</option>
                <option value="higher">Higher quality</option>
              </select>
            </label>
          </div>

          <h3 className="subhead">Optional YouTube metadata</h3>
          <p className="hint">Saved next to the final export as .json / .txt (no upload to YouTube).</p>
          <div className="meta-form">
            <label>
              Title
              <input
                value={ytMeta.title ?? ''}
                onChange={(e) => setYtMeta({ ...ytMeta, title: e.target.value })}
                disabled={jobBusy}
              />
            </label>
            <label>
              Description
              <textarea
                rows={3}
                value={ytMeta.description ?? ''}
                onChange={(e) => setYtMeta({ ...ytMeta, description: e.target.value })}
                disabled={jobBusy}
              />
            </label>
            <div className="form-row">
              <label>
                Match date
                <input
                  type="date"
                  value={ytMeta.match_date ?? ''}
                  onChange={(e) => setYtMeta({ ...ytMeta, match_date: e.target.value })}
                  disabled={jobBusy}
                />
              </label>
              <label>
                Competition
                <input
                  value={ytMeta.competition ?? ''}
                  onChange={(e) => setYtMeta({ ...ytMeta, competition: e.target.value })}
                  disabled={jobBusy}
                />
              </label>
            </div>
            <div className="form-row">
              <label>
                Home team
                <input
                  value={ytMeta.team_home ?? ''}
                  onChange={(e) => setYtMeta({ ...ytMeta, team_home: e.target.value })}
                  disabled={jobBusy}
                />
              </label>
              <label>
                Away team
                <input
                  value={ytMeta.team_away ?? ''}
                  onChange={(e) => setYtMeta({ ...ytMeta, team_away: e.target.value })}
                  disabled={jobBusy}
                />
              </label>
            </div>
          </div>

          <div className="actions">
            <button
              type="button"
              className="secondary-btn"
              onClick={() => void onStartRender('preview')}
              disabled={jobBusy}
            >
              {renderBusy && resolution === '1280x720' ? 'Rendering…' : 'Generate 720p preview'}
            </button>
            <button
              type="button"
              className="primary-btn"
              onClick={() => void onStartRender('export')}
              disabled={jobBusy}
            >
              {renderBusy && resolution === '1920x1080' ? 'Exporting…' : 'Export YouTube 1080p'}
            </button>
            <button
              type="button"
              className="secondary-btn"
              onClick={() => void onCancelJob()}
              disabled={!renderBusy}
            >
              Cancel
            </button>
          </div>
          {estimatedBytes != null && (
            <p className="hint">Estimated output size: ~{formatBytes(estimatedBytes)}</p>
          )}
          {job && job.type === 'render' && (
            <div className="job-status">
              <p>
                Status: <strong>{job.status}</strong>
                {job.message ? ` — ${job.message}` : ''}
              </p>
              <div className="progress">
                <div className="progress-bar" style={{ width: `${job.progress * 100}%` }} />
              </div>
              <p className="hint">{(job.progress * 100).toFixed(0)}%</p>
            </div>
          )}
          {exportInfo && (
            <div className="seed-info">
              <p>
                Output: <strong>{exportInfo.resolution}</strong> · {exportInfo.mode} ·{' '}
                {exportInfo.quality} · {formatBytes(exportInfo.file_size_bytes)} ·{' '}
                {exportInfo.frame_count} frames
                {exportInfo.has_audio ? ' · audio preserved' : ' · no audio'}
              </p>
              <video
                className="result-video"
                controls
                src={exportDownloadUrl(exportInfo.export_id)}
              />
              <div className="actions">
                <a
                  className="primary-btn link-btn"
                  href={exportDownloadUrl(exportInfo.export_id)}
                  download={`ballframe_${exportInfo.resolution}_${exportInfo.export_id}.mp4`}
                >
                  Download MP4
                </a>
                {exportInfo.youtube_metadata_url && (
                  <a
                    className="secondary-btn link-btn"
                    href={exportYoutubeMetadataUrl(exportInfo.export_id)}
                    download={`ballframe_${exportInfo.export_id}_youtube.json`}
                  >
                    Download YouTube metadata
                  </a>
                )}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  )
}

export default App
