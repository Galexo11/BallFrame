# BallFrame

Local-first MVP that turns equirectangular 360° football MP4 footage into a watchable 16:9 YouTube video.

**Status:** MVP complete (Phases 1–7).

## What it does

1. Upload an exported equirectangular 360° match MP4  
2. Click the ball on the first frame  
3. Track the ball and build a smoothed virtual-camera path  
4. Render a 1280×720 preview and/or 1920×1080 YouTube-ready export  
5. Optionally save YouTube title/description metadata beside the file  

## Requirements

- Python 3.11+ (3.13 tested)
- Node.js 20+ and npm
- FFmpeg + ffprobe (portable install supported; see below)

### Install FFmpeg on Windows

**Recommended (no admin):**

```powershell
.\scripts\setup_ffmpeg.ps1
```

Installs `tools/ffmpeg/bin/ffmpeg.exe` and `ffprobe.exe`. BallFrame prefers these over system PATH.

**Alternative:** install system-wide and put `ffmpeg` / `ffprobe` on `PATH`.

## Setup

From the repository root:

```powershell
# FFmpeg (once)
.\scripts\setup_ffmpeg.ps1

# Backend
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt

# Frontend
cd frontend
npm install
cd ..
```

First ball detection downloads YOLO26 weights automatically (`yolo26x.pt` on click, `yolo26l.pt` while tracking).

## Run (two terminals)

**Terminal 1 — API**

```powershell
.\backend\.venv\Scripts\Activate.ps1
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 — UI**

```powershell
cd frontend
npm run dev
```

- UI: http://127.0.0.1:5173  
- API docs: http://127.0.0.1:8000/docs  
- Health: http://127.0.0.1:8000/api/health  

## Workflow

1. Open the UI and confirm System status is ready (`ffmpeg` / `ffprobe` / YOLO deps OK).  
2. Choose source mode — **360° equirectangular** or **Flat / cinematic (2.35:1)** — then upload an **MP4**, **or Open** a video already in `data/uploads/`. Reloading does not delete uploads; the last video is restored when possible. The same file again (name+size or content hash) reuses the existing copy.  
3. Review source metadata and preview frame.  
4. Click the football on the preview.  
5. **Start tracking** (builds track path + camera path).  
6. Optionally fill YouTube metadata.  
7. **Generate 720p preview** and/or **Export YouTube 1080p**.  
8. Preview in the player, then download the MP4 (and metadata JSON if present).  

### Ball selection (first click)

Clicking the preview runs **YOLO26x** on multi-scale crops around your click (with light upscaling so small/distant balls are easier to see). Tracking uses **YOLO26l** on search crops. False positives are filtered by shape and distance; `candidates` counts only nearby plausible boxes. If nothing usable is found, BallFrame stores a **manual** seed on the click so tracking can still start.

### Per-frame track statuses

While tracking, each frame is labeled with one of these statuses (also shown live in the UI):

| Status | Meaning |
|--------|---------|
| `seed` | Frame 0 from a manual click seed (YOLO missed on click) |
| `detected` | YOLO lock in the crop around the predicted / last ball position |
| `tracked` | OpenCV visual tracker holding the ball between YOLO checks |
| `predicted` | Short Kalman coast between routine detection intervals |
| `coasting` | No fresh measurement for a while; still predicting and **still trying YOLO** every frame in a larger search crop |
| `lost` | No measurement for longer than the coast budget (~120 frames). Position freezes at the last good lock, but YOLO **keeps trying to reacquire** around the prediction and last good point |

**Job-level statuses** (upload / track / render): `queued` → `running` → `completed` / `failed` / `cancelled` (or `cancelling` while stop is requested).

Low-confidence ranges in the saved track path are stretches of `coasting` / `lost` frames.

### Camera path (after tracking)

Tracking stores ball positions only — **not a video**. As soon as tracking finishes, BallFrame also builds a **camera path** (yaw/pitch for the virtual 16:9 view).

Framing is **broadcast-style** (~72° FOV): the camera holds while the ball is safely inside the frame, then pans smoothly only when the ball approaches the edge. After a lost stretch, the track **walks** back to the ball instead of teleporting. Rebuild camera path (or re-track) + re-render to pick up framing/track changes.

### Output (YouTube-ready defaults)

| Setting | Preview | Export options |
|---------|---------|----------------|
| Resolution | 1280×720 | 1280×720, 1920×1080, 2560×1440, **3840×2160 (4K)** |
| Aspect | 16:9 | 16:9 |
| Video | H.264 High, `yuv420p` | H.264 High, `yuv420p` |
| Audio | AAC when source has audio | AAC 48 kHz stereo when source has audio |
| Container | MP4 +faststart | MP4 +faststart |
| Quality presets | fast / balanced / higher | fast / balanced / higher |

Balanced export defaults: FFmpeg `medium` + CRF ~20 + AAC ~192 kbps.

**GPU note:** Detection/tracking uses CUDA when PyTorch sees a GPU (`torch` health line). Perspective rendering is currently CPU (OpenCV warp + FFmpeg `libx264`). A GPU can speed YOLO a lot; encode can use NVENC later, but the per-frame equirect→perspective warp is still the main cost today.

## Convert MOV → MP4

```powershell
.\tools\ffmpeg\bin\ffmpeg.exe -i input.mov -c:v libx264 -pix_fmt yuv420p -c:a aac -ar 48000 -movflags +faststart output.mp4
```

If the MOV is already H.264/AAC:

```powershell
.\tools\ffmpeg\bin\ffmpeg.exe -i input.mov -c copy -movflags +faststart output.mp4
```

## Tests

```powershell
.\backend\.venv\Scripts\Activate.ps1
cd backend
pytest
```

Optional live smoke (API must be running on port 8000):

```powershell
# from repo root
.\backend\.venv\Scripts\python.exe backend\scripts\smoke_e2e_acceptance.py
```

## API summary

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/health` | Dependency checks |
| POST | `/api/videos` | Upload MP4 |
| GET | `/api/videos/{id}/metadata` | Video metadata |
| GET | `/api/videos/{id}/preview` | First-frame JPEG |
| POST | `/api/videos/{id}/select-ball` | Ball seed from click |
| GET | `/api/videos/{id}/ball-seed` | Saved ball seed |
| POST | `/api/videos/{id}/track` | Start tracking job |
| GET | `/api/videos/{id}/track` | Track path |
| POST/GET | `/api/videos/{id}/camera-path` | Camera path |
| POST | `/api/videos/{id}/render` | Preview or export render |
| PUT/GET | `/api/videos/{id}/youtube-metadata` | Optional metadata |
| GET | `/api/exports/{id}` | Download MP4 |
| GET | `/api/exports/{id}/info` | Export info |
| GET | `/api/exports/{id}/youtube-metadata` | Sidecar JSON |
| GET | `/api/jobs/{id}` | Job progress |
| POST | `/api/jobs/{id}/cancel` | Cancel job |

Data lives under `data/uploads/{video_id}/`. Render temps under `data/temp/` are deleted after success.

## Troubleshooting

| Problem | What to do |
|---------|------------|
| Health shows ffmpeg/ffprobe missing | Run `.\scripts\setup_ffmpeg.ps1`, restart API |
| Upload rejected | Use `.mp4` only; export equirectangular from Insta360 (not raw `.insv`) |
| Ball not detected on click | Click the centre of the ball; UI shows `yolo` vs `manual` seed |
| Track shows lots of `lost` / low-confidence ranges | Ball left the search crop or was occluded; YOLO still reacquires when it reappears nearby — restart track after a clearer first-frame click if needed |
| Tracking/render fails | Check `/api/health`, ensure YOLO model downloaded, read job `error` message |
| No audio in export | Source may have no audio stream; ffprobe must be available for reliable detection |
| UI cannot reach API | Start backend on `127.0.0.1:8000`; frontend proxies `/api` |

## MVP acceptance checklist

- [x] Starts locally with documented commands  
- [x] Upload equirectangular MP4  
- [x] Display metadata  
- [x] Manual ball selection on first frame  
- [x] Tracked ball path stored separately  
- [x] Smoothed virtual camera path (yaw/pitch)  
- [x] 1280×720 preview render  
- [x] 1920×1080 final export  
- [x] Audio preserved/synced when present  
- [x] H.264 + AAC + `yuv420p` + faststart  
- [x] Direct YouTube upload compatibility (no watermark/branding)  
- [x] Safe temp-file cleanup  
- [x] Clear error messages for common failures  
- [x] Core unit/API tests pass  

## Notes / non-goals

- Equirectangular MP4 only (no `.insv`, no Insta360 SDK)  
- No custom model training, player recognition, cloud, accounts, or direct YouTube upload  
- Max upload size: 10 GiB  
- Local development only for this MVP  
