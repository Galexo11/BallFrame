from pathlib import Path

# Project root: BallFrame/
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
TEMP_DIR = DATA_DIR / "temp"

MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024  # 10 GiB
ALLOWED_CONTENT_TYPES = {
    "video/mp4",
    "application/mp4",
    "video/quicktime",  # some browsers mislabel mp4
}
ALLOWED_EXTENSIONS = {".mp4"}

UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
