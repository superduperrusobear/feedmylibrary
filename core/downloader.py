import threading
import time
from pathlib import Path

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from core import net
from core.errors import AppError, is_permanent_ytdlp
from core.probe import AUDIO_FORMAT, VIDEO_FORMAT, ytdlp_opts

RETRY_DELAYS = (2, 5)
MAX_CONCURRENT_DOWNLOADS = 3

_slots = threading.BoundedSemaphore(MAX_CONCURRENT_DOWNLOADS)


def _fetch(url: str, opts: dict, max_filesize: int | None = None) -> Path:
    url = net.require_public_url(url)
    extra = dict(opts)
    if max_filesize and max_filesize > 0:
        extra["max_filesize"] = max_filesize
    with _slots:
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                with YoutubeDL(ytdlp_opts(**extra)) as ydl:
                    info = ydl.extract_info(url, download=True)
                downloads = (info or {}).get("requested_downloads") or []
                if not downloads or not downloads[0].get("filepath"):
                    if max_filesize:
                        raise AppError("exceeds size or quota limit")
                    raise AppError("download failed")
                return Path(downloads[0]["filepath"])
            except DownloadError as e:
                if is_permanent_ytdlp(e) or attempt >= len(RETRY_DELAYS):
                    raise
                time.sleep(RETRY_DELAYS[attempt])


def download(url: str, dest_dir: Path, max_filesize: int | None = None) -> Path:
    return _fetch(
        url,
        {
            "format": AUDIO_FORMAT,
            "outtmpl": str(dest_dir / "%(id)s.%(ext)s"),
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "best"}],
        },
        max_filesize=max_filesize,
    )


def download_video(url: str, dest_dir: Path, max_filesize: int | None = None) -> Path:
    return _fetch(
        url,
        {
            "format": VIDEO_FORMAT,
            "merge_output_format": "mp4",
            "outtmpl": str(dest_dir / "%(id)s.%(ext)s"),
        },
        max_filesize=max_filesize,
    )
