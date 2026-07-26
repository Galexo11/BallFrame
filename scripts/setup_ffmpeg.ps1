# Download portable FFmpeg essentials into tools/ffmpeg/bin (no admin required).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root "tools"
$Zip = Join-Path $Tools "ffmpeg-release-essentials.zip"
$Extract = Join-Path $Tools "ffmpeg-extract"
$Bin = Join-Path $Tools "ffmpeg\bin"

New-Item -ItemType Directory -Force -Path $Tools | Out-Null
Write-Host "Downloading FFmpeg essentials..."
Invoke-WebRequest -Uri "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile $Zip -UseBasicParsing

if (Test-Path $Extract) { Remove-Item $Extract -Recurse -Force }
Expand-Archive -Path $Zip -DestinationPath $Extract -Force

$ffmpeg = Get-ChildItem -Path $Extract -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
$ffprobe = Get-ChildItem -Path $Extract -Recurse -Filter "ffprobe.exe" | Select-Object -First 1
if (-not $ffmpeg -or -not $ffprobe) {
    throw "Could not find ffmpeg.exe / ffprobe.exe in the downloaded archive."
}

New-Item -ItemType Directory -Force -Path $Bin | Out-Null
Copy-Item $ffmpeg.FullName (Join-Path $Bin "ffmpeg.exe") -Force
Copy-Item $ffprobe.FullName (Join-Path $Bin "ffprobe.exe") -Force

Remove-Item $Zip -Force
Remove-Item $Extract -Recurse -Force

& (Join-Path $Bin "ffmpeg.exe") -version | Select-Object -First 1
& (Join-Path $Bin "ffprobe.exe") -version | Select-Object -First 1
Write-Host "Installed to $Bin"
