import os
from pathlib import Path, PurePosixPath

from dotenv import load_dotenv

load_dotenv()

MUSIC_DIR_NAME = "music"
VIDEO_DIR_NAME = "videos"
VERSIONS_DIR_NAME = ".versions"


def _env(name: str, default: str = "") -> str:
    return os.getenv(name) or default


def _root(name: str, media: Path | None, sub: str, fallback: str) -> Path:
    if _env(name):
        return Path(_env(name))
    return media / sub if media else Path(fallback)


def _remote(name: str, media_path: str, local: Path, media: Path | None, sub: str) -> str:
    if _env(name):
        return _env(name).rstrip("/")
    if media is not None and local.is_relative_to(media):
        return str(PurePosixPath(media_path) / local.relative_to(media).as_posix())
    return str(PurePosixPath(media_path) / sub)


TELEGRAM_TOKEN = _env("TELEGRAM_TOKEN")
ADMIN_TELEGRAM_ID = int(_env("ADMIN_TELEGRAM_ID", "0"))
INVITE_DAYS = int(_env("INVITE_DAYS", "7"))

MEDIA_DIR = Path(_env("MEDIA_DIR")) if _env("MEDIA_DIR") else None
LIBRARY_ROOT = _root("LIBRARY_ROOT", MEDIA_DIR, MUSIC_DIR_NAME, "library")
VIDEO_ROOT = _root("VIDEO_ROOT", MEDIA_DIR, VIDEO_DIR_NAME, "videos")
VERSIONS_ROOT = _root("VERSIONS_ROOT", MEDIA_DIR, VERSIONS_DIR_NAME, "versions")
DB_PATH = Path(_env("DB_PATH", "data/feedmylibrary.db"))
EXTRA_FORMATS = tuple(f.strip().lower() for f in _env("EXTRA_FORMATS").split(",") if f.strip())

VIDEO_LEASE_DEFAULT = _env("VIDEO_LEASE_DEFAULT", "4h")
TELEGRAM_UPLOAD_LIMIT = _env("TELEGRAM_UPLOAD_LIMIT", "50M")
MB_MIN_SCORE = int(_env("MB_MIN_SCORE", "85"))
USER_AGENT = _env("USER_AGENT", "feedmylibrary/0.1")

JELLYFIN_URL = _env("JELLYFIN_URL").rstrip("/")
JELLYFIN_PUBLIC_URL = _env("JELLYFIN_PUBLIC_URL", JELLYFIN_URL).rstrip("/")
JELLYFIN_API_KEY = _env("JELLYFIN_API_KEY")
JELLYFIN_MEDIA_PATH = _env("JELLYFIN_MEDIA_PATH", str(MEDIA_DIR.as_posix()) if MEDIA_DIR else "/media").rstrip("/")
JELLYFIN_MUSIC_PATH = _remote("JELLYFIN_MUSIC_PATH", JELLYFIN_MEDIA_PATH, LIBRARY_ROOT, MEDIA_DIR, MUSIC_DIR_NAME)
JELLYFIN_VIDEO_PATH = _remote("JELLYFIN_VIDEO_PATH", JELLYFIN_MEDIA_PATH, VIDEO_ROOT, MEDIA_DIR, VIDEO_DIR_NAME)
