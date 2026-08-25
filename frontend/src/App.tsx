import { useEffect, useRef, useState, type ChangeEvent, type MouseEvent } from 'react'
import {
  cancelJob,
  exportDownloadUrl,
  exportYoutubeMetadataUrl,
  fetchBallSeed,
  fetchCameraPath,
  fetchHealth,
  fetchJob,
  fetchMetadata,
  fetchTrackPath,
  fetchVideoLibrary,
  fetchYoutubeMetadata,
  previewUrl,
  rebuildCameraPath,
  saveYoutubeMetadata,
  selectBall,
  setVideoMode,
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
  VideoLibraryItem,
  VideoMetadata,
  VideoMode,
  YouTubeMetadata,
} from './types'

const LAST_VIDEO_KEY = 'ballframe-last-video-id'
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

const JOB_STATUS_LABELS: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  cancelling: 'Cancelling',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
}

const TRACK_FRAME_STATUS_LABELS: Record<string, string> = {
  seed: 'Seed',
  detected: 'Detected',
  tracked: 'Tracked',
  predicted: 'Predicted',
  coasting: 'Coasting',
  lost: 'Lost',
}

const TRACK_FRAME_STATUS_HELP: Record<string, string> = {
  detected: 'YOLO found the ball in this frame (strong lock).',
  tracked:
    'OpenCV visual tracker held the ball between YOLO checks (common on flat video; rare on tiny 360° balls).',
  predicted: 'Short Kalman guess between routine detection checks — usually fine.',
  coasting: 'No fresh lock for a while; still predicting and searching a larger crop.',
  lost: 'No lock for a long stretch; position frozen at last good point while YOLO keeps trying to reacquire.',
  seed: 'Frame 0 from your click when YOLO missed — tracking still starts from that spot.',
}

function parseTrackFrameStatus(message: string): string | null {
  const match = message.match(/\((seed|detected|tracked|predicted|coasting|lost)\)\s*$/i)
  return match ? match[1].toLowerCase() : null
}

function StatusBadge({
  kind,
  status,
}: {
  kind: 'job' | 'track'
  status: string
}) {
  const labels = kind === 'job' ? JOB_STATUS_LABELS : TRACK_FRAME_STATUS_LABELS
  const label = labels[status] ?? status
  const title = kind === 'track' ? TRACK_FRAME_STATUS_HELP[status] : undefined
  return (
    <span className={`status-badge status-${kind}-${status}`} title={title}>
      {label}
    </span>
  )
}

function PitchProgress({ value }: { value: number }) {
  const pct = Math.min(100, Math.max(0, Number.isFinite(value) ? value : 0))
  const scored = pct >= 99.5
  return (
    <div
      className={`progress${scored ? ' progress--goal' : ''}`}
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
      style={{ ['--progress' as string]: `${pct}%` }}
    >
      <div className="progress-track">
        <div className="progress-bar" />
        <span className="progress-ball" aria-hidden="true" />
      </div>
      <span className="progress-goal" aria-hidden="true">
        <span className="progress-goal-post left" />
        <span className="progress-goal-net" />
        <span className="progress-goal-post right" />
        <span className="progress-goal-bar" />
      </span>
      {scored ? <span className="progress-goal-text">Goal!</span> : null}
    </div>
  )
}

function usePitchScrollProgress(): number {
  const [progress, setProgress] = useState(0)

  useEffect(() => {
    let frame = 0

    const update = () => {
      frame = 0
      const maxScroll = Math.max(
        1,
        document.documentElement.scrollHeight - window.innerHeight,
      )
      const next = Math.min(1, Math.max(0, window.scrollY / maxScroll))
      setProgress(next)
    }

    const onScroll = () => {
      if (frame) return
      frame = window.requestAnimationFrame(update)
    }

    update()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      if (frame) window.cancelAnimationFrame(frame)
    }
  }, [])

  return progress
}

function readStoredTheme(): 'dark' | 'light' {
  try {
    const stored = localStorage.getItem('ballframe-theme')
    if (stored === 'light' || stored === 'dark') return stored
  } catch {
    /* ignore */
  }
  return 'dark'
}

function App() {
  const pitchProgress = usePitchScrollProgress()
  const [theme, setTheme] = useState<'dark' | 'light'>(readStoredTheme)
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
  const [uploadPercent, setUploadPercent] = useState(0)
  const [detecting, setDetecting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selectedName, setSelectedName] = useState<string | null>(null)
  const [library, setLibrary] = useState<VideoLibraryItem[]>([])
  const [libraryMessage, setLibraryMessage] = useState<string | null>(null)
  const [openingId, setOpeningId] = useState<string | null>(null)
  const [videoMode, setVideoModeState] = useState<VideoMode>('equirect')
  const previewRef = useRef<HTMLImageElement | null>(null)
  const didRestoreRef = useRef(false)

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    try {
      localStorage.setItem('ballframe-theme', theme)
    } catch {
      /* ignore */
    }
  }, [theme])

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch((err: unknown) => {
        setHealthError(err instanceof Error ? err.message : 'Failed to reach API')
      })
  }, [])

  async function refreshLibrary() {
    try {
      const items = await fetchVideoLibrary()
      setLibrary(items)
    } catch {
      // library is optional convenience
    }
  }

  useEffect(() => {
    void refreshLibrary()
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

  async function openExistingVideo(
    videoId: string,
    note?: string,
    options?: { softMissing?: boolean },
  ) {
    setOpeningId(videoId)
    setError(null)
    setLibraryMessage(note ?? null)
    setJob(null)
    setExportInfo(null)
    setEstimatedBytes(null)
    setUploadPercent(0)
    try {
      const meta = await fetchMetadata(videoId)
      setMetadata(meta)
      setVideoModeState(meta.video_mode === 'flat' ? 'flat' : 'equirect')
      setSelectedName(meta.filename)
      try {
        localStorage.setItem(LAST_VIDEO_KEY, videoId)
      } catch {
        /* ignore */
      }

      try {
        setBallSeed(await fetchBallSeed(videoId))
      } catch {
        setBallSeed(null)
      }
      try {
        setTrackPath(await fetchTrackPath(videoId))
      } catch {
        setTrackPath(null)
      }
      try {
        setCameraPath(await fetchCameraPath(videoId))
      } catch {
        setCameraPath(null)
      }
      try {
        const existing = await fetchYoutubeMetadata(videoId)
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
      await refreshLibrary()
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to open saved video'
      const missing =
        /not found|metadata not found/i.test(message) || message.includes(videoId)
      if (options?.softMissing && missing) {
        try {
          localStorage.removeItem(LAST_VIDEO_KEY)
        } catch {
          /* ignore */
        }
        setMetadata(null)
        setBallSeed(null)
        setTrackPath(null)
        setCameraPath(null)
        setSelectedName(null)
        setLibraryMessage(
          'Previous session was cleared (upload folder empty or video removed). Choose an MP4 to start again.',
        )
        setError(null)
        await refreshLibrary()
      } else {
        setError(message)
      }
    } finally {
      setOpeningId(null)
    }
  }

  useEffect(() => {
    if (didRestoreRef.current) return
    didRestoreRef.current = true
    try {
      const last = localStorage.getItem(LAST_VIDEO_KEY)
      if (last && /^[0-9a-f]{32}$/.test(last)) {
        void openExistingVideo(last, 'Restored last session from data/uploads.', {
          softMissing: true,
        })
      }
    } catch {
      /* ignore */
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- restore once on mount
  }, [])

  async function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return

    setSelectedName(file.name)
    setError(null)
    setLibraryMessage(null)
    setJob(null)
    setExportInfo(null)
    setEstimatedBytes(null)
    setUploadPercent(0)

    try {
      if (!file.name.toLowerCase().endsWith('.mp4')) {
        throw new Error('Only MP4 files are supported.')
      }
      // Client-side guard matching backend 10 GiB limit.
      const maxBytes = 10 * 1024 * 1024 * 1024
      if (file.size > maxBytes) {
        throw new Error('File exceeds the 10 GB upload limit.')
      }

      // Fast local match: same filename + size already in data/uploads.
      const items = library.length ? library : await fetchVideoLibrary()
      setLibrary(items)
      const match = items.find(
        (item) => item.filename === file.name && item.file_size_bytes === file.size,
      )
      if (match) {
        await openExistingVideo(
          match.video_id,
          `Already uploaded — opened existing copy (${match.filename}).`,
        )
        return
      }

      setMetadata(null)
      setBallSeed(null)
      setTrackPath(null)
      setCameraPath(null)
      setUploading(true)
      const result = await uploadVideo(file, setUploadPercent, videoMode)
      if (result.reused) {
        await openExistingVideo(
          result.video_id,
          result.message ?? 'Same file content already uploaded — reusing it.',
        )
      } else {
        setMetadata(result.metadata)
        setVideoModeState(result.metadata.video_mode === 'flat' ? 'flat' : 'equirect')
        try {
          localStorage.setItem(LAST_VIDEO_KEY, result.metadata.video_id)
        } catch {
          /* ignore */
        }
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
        await refreshLibrary()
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
    // Preview is always quick 720p; export uses the selected resolution (incl. 4K).
    const res: RenderResolution = mode === 'preview' ? '1280x720' : resolution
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
  const trackFrameStatus =
    job?.type === 'track' ? parseTrackFrameStatus(job.message) : null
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
    <>
      <button
        type="button"
        className={`theme-toggle${theme === 'light' ? ' theme-toggle--on' : ''}`}
        onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        aria-label={theme === 'dark' ? 'Turn light on' : 'Turn light off'}
        aria-pressed={theme === 'light'}
        title={theme === 'light' ? 'Light theme (on)' : 'Dark theme (off)'}
      >
        <svg
          className="theme-bulb"
          viewBox="0 0 24 24"
          width="22"
          height="22"
          aria-hidden="true"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path
            className="theme-bulb-glass"
            d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.8c.5.4.8.9.9 1.5h5.2c.1-.6.4-1.1.9-1.5A6 6 0 0 0 12 3z"
            fill="currentColor"
            fillOpacity="0.22"
          />
          <path className="theme-bulb-rays" d="M12 1v1M3.5 12H2M5 5l-.8-.8M19 5l.8-.8M21 12h1.5" />
        </svg>
      </button>

      <div
        className="pitch-bg"
        aria-hidden="true"
        style={{ ['--pitch-progress' as string]: pitchProgress }}
      >
        <div className="pitch-sky" />
        <div className="pitch-field">
          <div className="pitch-stripes" />
          <div className="pitch-markings">
            <div className="pitch-outline" />
            <div className="pitch-halfway" />
            <div className="pitch-circle" />
            <div className="pitch-spot" />
            <div className="pitch-box pitch-box-top" />
            <div className="pitch-box pitch-box-bottom" />
          </div>
        </div>
      </div>

      <div className="app">
      <header className="header">
        <div className="brand">
          <img
            className="brand-logo"
            src="/ballframe-logo.png"
            alt=""
            width={72}
            height={72}
          />
          <div className="brand-text">
            <h1>BallFrame</h1>
            <p className="tagline">
              Turn 360° match footage into a clean YouTube-ready 16:9 video
            </p>
          </div>
        </div>
      </header>

      <section className="panel">
        <h2>
          <span className="step">1</span>
          System status
        </h2>
        {healthError && <p className="error">{healthError}</p>}
        {health && (
          <>
            <div className="status-line">
              <span className={`pill${health.ready ? '' : ' bad'}`}>
                API {health.status}
                {health.ready ? ' · ready' : ' · not ready'}
              </span>
            </div>
            <ul className="deps">
              {health.dependencies.map((dep) => (
                <li key={dep.name} className={dep.available ? 'ok' : 'bad'}>
                  <strong>{dep.name}</strong>: {dep.available ? 'ok' : 'missing'}
                  {dep.message ? ` · ${dep.message}` : ''}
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
        <h2>
          <span className="step">2</span>
          Upload equirectangular MP4
        </h2>
        <p className="hint">
          Export from Insta360 (or similar) as equirectangular MP4, then upload here.
        </p>
        <p className="hint">
          Stored locally under <code>data/uploads/</code> (not cloud). Max size: 10 GB.
          Reload keeps files — reopen from the library below (or pick the same MP4 and
          BallFrame will reuse it).
        </p>

        <div className="mode-picker" role="radiogroup" aria-label="Source video mode">
          <p className="mode-picker-label" id="mode-picker-label">
            Choose source type
          </p>
          <button
            type="button"
            role="radio"
            className={`mode-option${videoMode === 'equirect' ? ' mode-option--active' : ''}`}
            onClick={() => setVideoModeState('equirect')}
            aria-checked={videoMode === 'equirect'}
            aria-labelledby="mode-picker-label"
          >
            <span className="mode-option-radio" aria-hidden="true" />
            <span className="mode-option-body">
              <span className="mode-option-title">
                360° equirectangular
                {videoMode === 'equirect' ? (
                  <em className="mode-option-badge">Selected</em>
                ) : null}
              </span>
              <span className="mode-option-desc">
                Insta360-style full sphere → virtual camera → YouTube 16:9
              </span>
            </span>
          </button>
          <button
            type="button"
            role="radio"
            className={`mode-option${videoMode === 'flat' ? ' mode-option--active' : ''}`}
            onClick={() => setVideoModeState('flat')}
            aria-checked={videoMode === 'flat'}
            aria-labelledby="mode-picker-label"
          >
            <span className="mode-option-radio" aria-hidden="true" />
            <span className="mode-option-body">
              <span className="mode-option-title">
                Flat / cinematic (2.35:1)
                {videoMode === 'flat' ? (
                  <em className="mode-option-badge">Selected</em>
                ) : null}
              </span>
              <span className="mode-option-desc">
                Normal camera widescreen → pan-crop 16:9 for YouTube (no sphere warp)
              </span>
            </span>
          </button>
        </div>
        <p className="hint">
          Tip: ~2.0:1 is often 360° equirect; ~2.35:1 is usually cinematic flat. Pick the
          matching mode before upload (or change it below after opening a saved video).
        </p>

        <div className="library-block">
          <div className="library-head">
            <h3>Saved in data/uploads</h3>
            <button
              type="button"
              className="secondary-btn library-refresh"
              onClick={() => void refreshLibrary()}
              disabled={uploading || openingId != null}
            >
              Refresh list
            </button>
          </div>
          {library.length === 0 ? (
            <p className="hint">No saved videos yet.</p>
          ) : (
            <ul className="library-list">
              {library.map((item) => (
                <li key={item.video_id}>
                  <div className="library-meta">
                    <strong>{item.filename}</strong>
                    <span>
                      {item.width}×{item.height} · {formatDuration(item.duration_seconds)} ·{' '}
                      {formatBytes(item.file_size_bytes)}
                    </span>
                    <span className="library-flags">
                      {item.video_mode === 'flat' ? 'flat' : '360°'}
                      {' · '}
                      {item.has_ball_seed ? 'seed' : 'no seed'}
                      {' · '}
                      {item.has_track ? 'tracked' : 'not tracked'}
                      {' · '}
                      {item.has_camera_path ? 'camera ready' : 'no camera'}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="primary-btn"
                    disabled={uploading || openingId != null}
                    onClick={() =>
                      void openExistingVideo(item.video_id, `Opened ${item.filename}`)
                    }
                  >
                    {openingId === item.video_id ? 'Opening…' : 'Open'}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <label className="file-label">
          <input
            type="file"
            accept="video/mp4,.mp4"
            onChange={onFileChange}
            disabled={uploading || health?.ready === false || openingId != null}
          />
          {uploading ? `Uploading… ${uploadPercent}%` : 'Choose MP4'}
        </label>
        {selectedName && <p className="hint">Selected: {selectedName}</p>}
        {libraryMessage && <p className="hint ok-hint">{libraryMessage}</p>}
        {uploading && (
          <div className="job-status">
            <PitchProgress value={uploadPercent} />
            <p className="hint">{uploadPercent}%</p>
          </div>
        )}
        {error && <p className="error">{error}</p>}
      </section>

      {metadata && (
        <section className="panel">
          <h2>
            <span className="step">3</span>
            Source video & ball selection
          </h2>
          <div className="meta-grid">
            <div className="meta-wide">
              <dt>Filename</dt>
              <dd title={metadata.filename}>{metadata.filename}</dd>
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
            <div className="meta-wide">
              <dt>Video ID</dt>
              <dd className="mono" title={metadata.video_id}>
                {metadata.video_id}
              </dd>
            </div>
            <div className="meta-wide">
              <dt>Source mode</dt>
              <dd>
                {metadata.video_mode === 'flat'
                  ? 'Flat / cinematic — 16:9 pan-crop'
                  : '360° equirectangular — virtual camera'}
              </dd>
            </div>
          </div>

          <div
            className="mode-picker mode-picker--compact"
            role="radiogroup"
            aria-label="Change source mode"
          >
            <p className="mode-picker-label">Source type</p>
            <button
              type="button"
              role="radio"
              className={`mode-option${videoMode === 'equirect' ? ' mode-option--active' : ''}`}
              disabled={jobBusy}
              aria-checked={videoMode === 'equirect'}
              onClick={() => {
                void (async () => {
                  try {
                    const meta = await setVideoMode(metadata.video_id, 'equirect')
                    setMetadata(meta)
                    setVideoModeState('equirect')
                    setCameraPath(null)
                    setLibraryMessage(
                      'Mode set to 360°. Rebuild camera path (or re-track) before rendering.',
                    )
                  } catch (err: unknown) {
                    setError(err instanceof Error ? err.message : 'Failed to set mode')
                  }
                })()
              }}
            >
              <span className="mode-option-radio" aria-hidden="true" />
              <span className="mode-option-body">
                <span className="mode-option-title">
                  360°
                  {videoMode === 'equirect' ? (
                    <em className="mode-option-badge">Selected</em>
                  ) : null}
                </span>
                <span className="mode-option-desc">Equirect</span>
              </span>
            </button>
            <button
              type="button"
              role="radio"
              className={`mode-option${videoMode === 'flat' ? ' mode-option--active' : ''}`}
              disabled={jobBusy}
              aria-checked={videoMode === 'flat'}
              onClick={() => {
                void (async () => {
                  try {
                    const meta = await setVideoMode(metadata.video_id, 'flat')
                    setMetadata(meta)
                    setVideoModeState('flat')
                    setCameraPath(null)
                    setLibraryMessage(
                      'Mode set to flat/cinematic. Rebuild camera path (or re-track) before rendering.',
                    )
                  } catch (err: unknown) {
                    setError(err instanceof Error ? err.message : 'Failed to set mode')
                  }
                })()
              }}
            >
              <span className="mode-option-radio" aria-hidden="true" />
              <span className="mode-option-body">
                <span className="mode-option-title">
                  Flat 2.35:1
                  {videoMode === 'flat' ? (
                    <em className="mode-option-badge">Selected</em>
                  ) : null}
                </span>
                <span className="mode-option-desc">Cinematic</span>
              </span>
            </button>
          </div>

          {metadata.preview_frame_url && (
            <div className="preview">
              <h3>Click the ball on the preview</h3>
              <p className="hint">
                Click the centre of the football. YOLO searches a crop around your click
                (manual seed is OK if YOLO misses a small/distant ball).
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
                      : ' (manual click box)'}
                  </p>
                  {ballSeed.source === 'yolo' && (
                    <p className="hint">
                      <strong>Conf</strong> is how sure YOLO is that the box is a football
                      (0–100%). Seed click uses a stronger model + multi-scale crops; higher
                      is better. ~30%+ is typical on 360° footage.
                    </p>
                  )}
                  <p>
                    Center: ({ballSeed.cx.toFixed(1)}, {ballSeed.cy.toFixed(1)}) · candidates:{' '}
                    {ballSeed.candidate_count}
                  </p>
                  <p className="hint">
                    <strong>Candidates</strong> = nearby plausible ball boxes after filtering
                    (shape + distance to your click). Ideally <code>1</code>; BallFrame always
                    picks the best. <code>0</code> means manual seed fallback.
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
          <h2>
            <span className="step">4</span>
            Track ball
          </h2>
          <p className="hint">
            Uses crop-YOLO around the ball, a visual tracker between checks, and Kalman
            prediction. Re-locks must match the seeded ball&apos;s look/size (rejects
            heads/ads/false sports-ball boxes). Prefer holding/coasting over jumping to
            the wrong object.
          </p>
          <div className="status-legend" aria-label="Track status meanings">
            <p className="status-legend-title">What the frame statuses mean</p>
            <ul className="status-help-list">
              {(
                [
                  'detected',
                  'tracked',
                  'predicted',
                  'coasting',
                  'lost',
                  'seed',
                ] as const
              ).map((status) => (
                <li key={status}>
                  <StatusBadge kind="track" status={status} />
                  <span>{TRACK_FRAME_STATUS_HELP[status]}</span>
                </li>
              ))}
            </ul>
          </div>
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
              <div className="status-row">
                <span className="status-label">Job</span>
                <StatusBadge kind="job" status={job.status} />
                {trackFrameStatus && (
                  <>
                    <span className="status-label">Frame</span>
                    <StatusBadge kind="track" status={trackFrameStatus} />
                  </>
                )}
              </div>
              {job.message && <p className="status-message">{job.message}</p>}
              {job.error && <p className="error">{job.error}</p>}
              <PitchProgress value={job.progress * 100} />
              <p className="hint">{(job.progress * 100).toFixed(0)}%</p>
            </div>
          )}
          {trackPath && (
            <div className="seed-info">
              <p>
                Path saved: <strong>{trackPath.frame_count}</strong> frames · detect every{' '}
                {trackPath.detect_interval}
              </p>
              <p className="hint">
                This is <strong>track data only</strong> (ball positions per frame) — not a
                playable video yet. A preview/export appears after you render in step 6.
              </p>
              <details className="details-box">
                <summary>
                  Tracking gaps — {trackPath.low_confidence_ranges.length} coasting/lost
                  range{trackPath.low_confidence_ranges.length === 1 ? '' : 's'}
                </summary>
                <div className="details-box-body">
                  <p className="hint">
                    Frame ranges where the lock was{' '}
                    <span className="hint-inline">
                      <StatusBadge kind="track" status="coasting" /> /{' '}
                      <StatusBadge kind="track" status="lost" />
                    </span>
                    . Camera may drift here until YOLO reacquires.
                  </p>
                  <p className="mono range-list">
                    {trackPath.low_confidence_ranges.length === 0
                      ? 'none'
                      : trackPath.low_confidence_ranges
                          .map(([a, b]) => `${a}–${b}`)
                          .join(', ')}
                  </p>
                </div>
              </details>
            </div>
          )}
        </section>
      )}

      {trackPath && (
        <section className="panel">
          <h2>
            <span className="step">5</span>
            Camera path
          </h2>
          <p className="hint">
            After <strong>Start tracking</strong> finishes, the camera path is built
            automatically — you usually skip this step and go to Render.
          </p>
          <p className="hint">
            Press <strong>Rebuild camera path</strong> only when you already have a track and
            want a new camera without re-tracking: e.g. after we change framing code, or after
            switching 360° ↔ flat mode. You do <em>not</em> need it after a normal successful
            track.
          </p>
          <p className="hint">
            Framing: hold while the ball is safely in the 16:9 view, pan only near the edge
            ({videoMode === 'flat'
              ? 'flat mode pans/crops inside the cinematic frame'
              : '360° mode aims a virtual camera inside the sphere'}
            ).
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
                Ready: <strong>{cameraPath.frame_count}</strong> frames · FOV{' '}
                {cameraPath.fov_deg}°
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
          <h2>
            <span className="step">6</span>
            Render & YouTube export
          </h2>
          <p className="hint">
            This is where the playable 16:9 video is created from your camera path. Preview
            is quick 720p; export can be 1080p, 1440p, or 4K (your source is 360° — output
            is a virtual camera crop, so 4K takes longer). H.264 / AAC / yuv420p / faststart.
          </p>
          <div className="form-row">
            <label>
              Export resolution
              <select
                value={resolution}
                onChange={(e) => setResolution(e.target.value as RenderResolution)}
                disabled={jobBusy}
              >
                <option value="1280x720">720p — 1280×720</option>
                <option value="1920x1080">Full HD — 1920×1080</option>
                <option value="2560x1440">Quad HD — 2560×1440</option>
                <option value="3840x2160">4K UHD — 3840×2160</option>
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
              {renderBusy ? 'Rendering…' : 'Generate 720p preview'}
            </button>
            <button
              type="button"
              className="primary-btn"
              onClick={() => void onStartRender('export')}
              disabled={jobBusy}
            >
              {renderBusy ? `Exporting ${resolution}…` : `Export ${resolution}`}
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
              <div className="status-row">
                <span className="status-label">Job</span>
                <StatusBadge kind="job" status={job.status} />
              </div>
              {job.message && <p className="status-message">{job.message}</p>}
              {job.error && <p className="error">{job.error}</p>}
              <PitchProgress value={job.progress * 100} />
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
    </>
  )
}

export default App
