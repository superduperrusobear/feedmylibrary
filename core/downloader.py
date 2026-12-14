from pathlib import Path

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from core.probe import AUDIO_FORMAT, BASE_OPTS, VIDEO_FORMAT

ATTEMPTS = 3


def _fetch(url: str, opts: dict) -> Path:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with YoutubeDL({**BASE_OPTS, **opts}) as ydl:
                info = ydl.extract_info(url, download=True)
            return Path(info["requested_downloads"][0]["filepath"])
        except DownloadError:
            if attempt == ATTEMPTS:
                raise


def download(url: str, dest_dir: Path) -> Path:
    return _fetch(
        url,
        {
            "format": AUDIO_FORMAT,
            "outtmpl": str(dest_dir / "%(id)s.%(ext)s"),
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "best"}],
        },
    )


def download_video(url: str, dest_dir: Path) -> Path:
    return _fetch(
        url,
        {
            "format": VIDEO_FORMAT,
            "merge_output_format": "mp4",
            "outtmpl": str(dest_dir / "%(id)s.%(ext)s"),
        },
    )
