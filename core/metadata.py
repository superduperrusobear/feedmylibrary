import logging
import re
import threading
import time
from dataclasses import replace
from difflib import SequenceMatcher

import requests

import config
from core.models import Track

MB_URL = "https://musicbrainz.org/ws/2/recording"
CAA_URL = "https://coverartarchive.org/release/{}/front-1200"
ITUNES_URL = "https://itunes.apple.com/search"
RELEASE_TYPES = {"Album", "EP", "Single"}
RETRIES = 3
SIMILARITY = 0.85
MB_MIN_SCORE = 85
BYTES_PER_KBIT = 125

JUNK = re.compile(
    r"\s*[\(\[][^\)\]]*\b(?:official|video|audio|lyrics?|visuali[sz]er|hq|hd|4k|free download)\b[^\)\]]*[\)\]]",
    re.I,
)
UPLOADER_JUNK = re.compile(r"\s*(?:-\s*topic|vevo|official)$", re.I)
SEPARATOR = re.compile(r"\s+[-–—]\s+")
BRACKETS = re.compile(r"[\(\[].*?[\)\]]")
NON_ALNUM = re.compile(r"[^a-z0-9]+")

log = logging.getLogger(__name__)
session = requests.Session()
session.headers["User-Agent"] = config.USER_AGENT
_lock = threading.Lock()
_last_call = 0.0


def clean(text: str) -> str:
    return " ".join(JUNK.sub("", text).split())


def normalize(text: str) -> str:
    return NON_ALNUM.sub(" ", BRACKETS.sub("", text.lower())).strip()


def similar(a: str, b: str) -> bool:
    a, b = normalize(a), normalize(b)
    if not a or not b:
        return False
    return a in b or b in a or SequenceMatcher(None, a, b).ratio() >= SIMILARITY


def estimate_size(info: dict) -> int:
    parts = info.get("requested_formats") or [info]
    size = sum(int(part.get("filesize") or part.get("filesize_approx") or 0) for part in parts)
    if size:
        return size
    return int((info.get("duration") or 0) * (info.get("abr") or info.get("tbr") or 0) * BYTES_PER_KBIT)


def from_source(info: dict) -> Track:
    title = clean(info.get("track") or info.get("title") or "")
    artist = info.get("artist") or ", ".join(info.get("artists") or [])
    if not artist:
        parts = SEPARATOR.split(title, maxsplit=1)
        if len(parts) == 2:
            artist, title = parts
        else:
            artist = UPLOADER_JUNK.sub("", info.get("uploader") or "").strip()
    return Track(
        source_url=info["webpage_url"],
        title=title,
        artist=artist,
        album=info.get("album") or "",
        genre=info.get("genre") or "",
        art_url=info.get("thumbnail") or "",
        duration=int(info.get("duration") or 0),
        size=estimate_size(info),
    )


def _throttled_get(url: str, **params) -> requests.Response:
    global _last_call
    for attempt in range(RETRIES):
        with _lock:
            wait = (1.0 + attempt * 2) - (time.monotonic() - _last_call)
            if wait > 0:
                time.sleep(wait)
            _last_call = time.monotonic()
        response = session.get(url, params=params, timeout=15)
        if response.status_code != 503:
            break
    response.raise_for_status()
    return response


def _quote(text: str) -> str:
    return '"' + text.replace('"', "").replace("\\", "") + '"'


def pick_release(releases: list[dict]) -> dict:
    for release in releases:
        if release.get("status") == "Official" and release.get("release-group", {}).get("primary-type") in RELEASE_TYPES:
            return release
    return releases[0] if releases else {}


def _cover_url(release_id: str | None) -> str:
    if not release_id:
        return ""
    url = CAA_URL.format(release_id)
    return url if session.head(url, allow_redirects=True, timeout=15).ok else ""


def musicbrainz(track: Track) -> dict | None:
    query = f"recording:{_quote(track.title)}"
    if track.artist:
        query += f" AND artist:{_quote(track.artist)}"
    recordings = _throttled_get(MB_URL, query=query, fmt="json", limit=5).json().get("recordings", [])
    if not recordings or int(recordings[0].get("score", 0)) < MB_MIN_SCORE:
        return None
    recording = recordings[0]
    release = pick_release(recording.get("releases", []))
    tags = sorted(recording.get("tags", []), key=lambda t: -t.get("count", 0))
    return {
        "title": recording["title"],
        "artist": "".join(c["name"] + c.get("joinphrase", "") for c in recording["artist-credit"]),
        "album": release.get("title", ""),
        "genre": tags[0]["name"].title() if tags else "",
        "art_url": _cover_url(release.get("id")),
    }


def itunes(track: Track) -> dict | None:
    if not track.artist:
        return None
    response = session.get(ITUNES_URL, params={"term": f"{track.artist} {track.title}", "entity": "song", "limit": 10}, timeout=15)
    response.raise_for_status()
    for result in response.json().get("results", []):
        if similar(result.get("trackName", ""), track.title) and similar(result.get("artistName", ""), track.artist):
            return {
                "title": result["trackName"],
                "artist": result["artistName"],
                "album": result.get("collectionName", ""),
                "genre": result.get("primaryGenreName", ""),
                "art_url": result.get("artworkUrl100", "").replace("100x100bb", "1200x1200bb"),
            }
    return None


PROVIDERS = {"MusicBrainz": musicbrainz, "iTunes": itunes}
NO_MATCH = "No match"


def enrich(track: Track) -> Track:
    found, matched = {}, []
    for name, provider in PROVIDERS.items():
        try:
            result = provider(track)
        except Exception as e:
            log.warning("%s lookup failed for %s: %s", name, track.source_url, e)
            continue
        if result:
            matched.append(name)
            for key, value in result.items():
                if value:
                    found.setdefault(key, value)
    return replace(track, **found, lookup=matched[0] if matched else NO_MATCH)
