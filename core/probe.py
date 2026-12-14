from yt_dlp import YoutubeDL

from core.errors import AppError

BASE_OPTS = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True}
AUDIO_FORMAT = "bestaudio/best"
VIDEO_FORMAT = "bv*[height<=1080][vcodec^=avc1]+ba[acodec^=mp4a]/bv*[height<=1080]+ba/b[height<=1080]/b"


def probe(url: str, fmt: str = AUDIO_FORMAT) -> dict:
    with YoutubeDL({**BASE_OPTS, "format": fmt}) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("_type") == "playlist":
        raise AppError("playlists are not supported")
    return info
