import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
ADMIN_TELEGRAM_ID = int(os.getenv("ADMIN_TELEGRAM_ID") or 0)
INVITE_DAYS = int(os.getenv("INVITE_DAYS") or 7)
LIBRARY_ROOT = Path(os.getenv("LIBRARY_ROOT") or "library")
VERSIONS_ROOT = Path(os.getenv("VERSIONS_ROOT") or "versions")
VIDEO_ROOT = Path(os.getenv("VIDEO_ROOT") or "videos")
VIDEO_LEASE_DEFAULT = os.getenv("VIDEO_LEASE_DEFAULT") or "4h"
TELEGRAM_UPLOAD_LIMIT = os.getenv("TELEGRAM_UPLOAD_LIMIT") or "50M"
JELLYFIN_URL = (os.getenv("JELLYFIN_URL") or "").rstrip("/")
JELLYFIN_PUBLIC_URL = (os.getenv("JELLYFIN_PUBLIC_URL") or JELLYFIN_URL).rstrip("/")
JELLYFIN_API_KEY = os.getenv("JELLYFIN_API_KEY") or ""
JELLYFIN_MUSIC_PATH = (os.getenv("JELLYFIN_MUSIC_PATH") or "/media/music").rstrip("/")
JELLYFIN_VIDEO_PATH = (os.getenv("JELLYFIN_VIDEO_PATH") or "/media/videos").rstrip("/")
EXTRA_FORMATS = tuple(f.strip().lower() for f in os.getenv("EXTRA_FORMATS", "").split(",") if f.strip())
DB_PATH = Path(os.getenv("DB_PATH") or "data/feedmylibrary.db")
MB_MIN_SCORE = int(os.getenv("MB_MIN_SCORE") or 85)
USER_AGENT = os.getenv("USER_AGENT") or "feedmylibrary/0.1"
