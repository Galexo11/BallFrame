# Local tools

## FFmpeg

BallFrame looks for FFmpeg here first:

```
tools/ffmpeg/bin/ffmpeg.exe
tools/ffmpeg/bin/ffprobe.exe
```

Install (PowerShell, from repo root):

```powershell
.\scripts\setup_ffmpeg.ps1
```

Or install system-wide and ensure `ffmpeg` / `ffprobe` are on `PATH`.
