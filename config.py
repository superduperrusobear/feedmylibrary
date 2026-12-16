import os
from pathlib import Path, PurePosixPath

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name) or default


TELEGRAM_TOKEN = _env("TELEGRAM_TOKEN")
ADMIN_TELEGRAM_ID = int(_env("ADMIN_TELEGRAM_ID", "0"))

MEDIA_DIR = Path(_env("MEDIA_DIR", "media"))
LIBRARY_ROOT = MEDIA_DIR / "music"
VIDEO_ROOT = MEDIA_DIR / "videos"
DB_PATH = Path(_env("DB_PATH", "data/feedmylibrary.db"))

USER_AGENT = _env("USER_AGENT", "feedmylibrary/0.1")
COOKIES_FILE = Path(_env("COOKIES_FILE")) if _env("COOKIES_FILE") else DB_PATH.parent / "cookies.txt"
COOKIES_DIR = DB_PATH.parent / "cookies"
YTDLP_PROXY = _env("YTDLP_PROXY")

JELLYFIN_URL = _env("JELLYFIN_URL").rstrip("/")
JELLYFIN_PUBLIC_URL = _env("JELLYFIN_PUBLIC_URL", JELLYFIN_URL).rstrip("/")
JELLYFIN_API_KEY = _env("JELLYFIN_API_KEY")
JELLYFIN_MEDIA_PATH = _env("JELLYFIN_MEDIA_PATH", MEDIA_DIR.as_posix()).rstrip("/")
JELLYFIN_MUSIC_PATH = str(PurePosixPath(JELLYFIN_MEDIA_PATH) / "music")
JELLYFIN_VIDEO_PATH = str(PurePosixPath(JELLYFIN_MEDIA_PATH) / "videos")


def jellyfin_enabled() -> bool:
    return bool(JELLYFIN_URL and JELLYFIN_API_KEY)


def cookies_file() -> Path | None:
    return COOKIES_FILE if COOKIES_FILE and COOKIES_FILE.is_file() else None
