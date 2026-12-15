import io
import logging
import time

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

import config
from core import net
from core.errors import AppError, is_permanent_ytdlp

log = logging.getLogger(__name__)

BASE_OPTS = {
    "quiet": True,
    "no_warnings": True,
    "noprogress": True,
    "noplaylist": True,
    "socket_timeout": 30,
    "retries": 3,
    "fragment_retries": 3,
    "sleep_interval_requests": 1,
}
AUDIO_FORMAT = "bestaudio/best"
VIDEO_FORMAT = "bv*[height<=1080][vcodec^=avc1]+ba[acodec^=mp4a]/bv*[height<=1080]+ba/b[height<=1080]/b"
PROBE_RETRY_DELAYS = (1, 3)


def ytdlp_opts(**extra) -> dict:
    opts = {**BASE_OPTS, **extra}
    cookies = config.cookies_file()
    if cookies is not None:
        try:
            opts["cookiefile"] = io.StringIO(cookies.read_text(encoding="utf-8", errors="replace"))
        except OSError as e:
            log.warning("cannot read cookies file %s: %s", cookies, e)
    if config.YTDLP_PROXY:
        opts["proxy"] = config.YTDLP_PROXY
    return opts


def probe(url: str, fmt: str = AUDIO_FORMAT) -> dict:
    net.require_public_url(url)
    for attempt in range(len(PROBE_RETRY_DELAYS) + 1):
        try:
            with YoutubeDL(ytdlp_opts(format=fmt)) as ydl:
                info = ydl.extract_info(url, download=False)
            break
        except DownloadError as e:
            if is_permanent_ytdlp(e) or attempt >= len(PROBE_RETRY_DELAYS):
                raise
            time.sleep(PROBE_RETRY_DELAYS[attempt])
    if info.get("_type") == "playlist":
        raise AppError("playlists are not supported")
    if info.get("is_live"):
        raise AppError("livestreams are not supported")
    return info
