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
DEEZER_URL = "https://api.deezer.com/search"
DEEZER_ALBUM_URL = "https://api.deezer.com/album/{}"

RELEASE_PRIORITY = {"Album": 3, "EP": 2, "Single": 1}
RETRIES = 2
SIMILARITY = 0.82
MIN_MATCH_SCORE = 0.84
MB_MIN_SCORE = 85
BYTES_PER_KBIT = 125
ENRICH_FIELDS = ("title", "artist", "album", "genre", "art_url")

JUNK = re.compile(
    r"\s*[\(\[][^\)\]]*\b(?:"
    r"official|music\s*video|lyric\s*video|lyrics?|audio|video|visuali[sz]er|"
    r"m/?v|hq|hd|4k|8k|uhd|free\s+download|out\s+now|exclusive|premiere|"
    r"explicit|clean\s+version|full\s+(?:song|audio|track|version)|"
    r"prod\.?\b|dir\.?\b|shot\s+by\b|w/?\s*lyrics|with\s+lyrics"
    r")[^\)\]]*[\)\]]",
    re.I,
)
TRAILING_PIPE = re.compile(
    r"\s*(?:\||//)\s*(?:official|lyrics?|audio|video|music\s*video|4k|hd|hq|vevo|worldstar|lyrical\s+lemonade).*$",
    re.I,
)
SHORT_LINKS = re.compile(r"https?://t\.co/\S+", re.I)
FEAT_BRACKET = re.compile(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with|w/)\s+[^\)\]]+[\)\]]", re.I)
FEAT_TRAILING = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.+$", re.I)
PROD_TRAILING = re.compile(r"\s+(?:prod\.?\s+by|prod\.?)\s+.+$", re.I)
ALBUM_SUFFIX = re.compile(r"\s*-\s*(?:single|ep)$", re.I)
UPLOADER_JUNK = re.compile(r"\s*(?:-\s*topic|vevo|official|music)$", re.I)
SEPARATOR = re.compile(r"\s+[-–—]\s+")
QUOTED_TITLE = re.compile(r'^([^"“”\-–—]{1,60}?)\s+["“]([^"“”]{1,120})["”]')
ARTIST_SPLIT = re.compile(r"\s*(?:,|&|\bfeat\.?|\bft\.?|\bfeaturing\b|\bwith\b|\bx\b)\s*", re.I)
BRACKETS = re.compile(r"[\(\[].*?[\)\]]")
NON_ALNUM = re.compile(r"[^a-z0-9]+")
DECADE_TAG = re.compile(r"^\d{2,4}s$")

VARIANT_WORDS = (
    "remix",
    "live",
    "acoustic",
    "instrumental",
    "karaoke",
    "tribute",
    "cover",
    "sped up",
    "slowed",
    "reverb",
    "nightcore",
    "8d",
    "radio edit",
    "a cappella",
    "acapella",
    "lullaby",
    "piano version",
    "lo-fi",
    "lofi",
)
COMPILATION_WORDS = ("greatest hits", "compilation", "best of", "now that's what i call", "anthology", "top hits")
JUNK_TAGS = {
    "seen live",
    "favorite",
    "favorites",
    "favourite",
    "favourites",
    "american",
    "british",
    "uk",
    "usa",
    "canadian",
    "english",
    "male vocalists",
    "female vocalists",
    "under 2000 listeners",
    "my music",
    "spotify",
}

log = logging.getLogger(__name__)
session = requests.Session()
session.headers["User-Agent"] = config.USER_AGENT
_lock = threading.Lock()
_last_call = 0.0


def clean(text: str) -> str:
    text = SHORT_LINKS.sub("", text)
    text = JUNK.sub("", text)
    text = TRAILING_PIPE.sub("", text)
    return " ".join(text.split())


def clean_query(text: str) -> str:
    text = clean(text)
    text = FEAT_BRACKET.sub("", text)
    text = FEAT_TRAILING.sub("", text)
    text = PROD_TRAILING.sub("", text)
    return " ".join(text.split())


def clean_album(text: str) -> str:
    return ALBUM_SUFFIX.sub("", text.strip()).strip()


def normalize(text: str) -> str:
    text = FEAT_TRAILING.sub("", PROD_TRAILING.sub("", BRACKETS.sub("", text.lower())))
    return NON_ALNUM.sub(" ", text).strip()


def _text_score(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ca, cb = na.replace(" ", ""), nb.replace(" ", "")
    if len(ca) >= 3 and ca == cb:
        return 0.96
    sa, sb = set(na.split()), set(nb.split())
    dice = (2 * len(sa & sb)) / (len(sa) + len(sb))
    seq = SequenceMatcher(None, na, nb).ratio()
    return max(dice, seq)


def _primary_artist(artist: str) -> str:
    parts = ARTIST_SPLIT.split(artist, maxsplit=1)
    return parts[0].strip() if parts else artist.strip()


def artist_score(a: str, b: str) -> float:
    direct = _text_score(a, b)
    pa, pb = _primary_artist(a), _primary_artist(b)
    primary = _text_score(pa, pb) * 0.95 if (pa and pb) else 0.0
    return max(direct, primary)


def similar(a: str, b: str) -> bool:
    return max(_text_score(a, b), artist_score(a, b)) >= SIMILARITY


def estimate_size(info: dict) -> int:
    parts = info.get("requested_formats") or [info]
    size = sum(int(part.get("filesize") or part.get("filesize_approx") or 0) for part in parts)
    if size:
        return size
    return int((info.get("duration") or 0) * (info.get("abr") or info.get("tbr") or 0) * BYTES_PER_KBIT)


def _native_tags_match_source(raw_title: str, uploader: str, native_track: str, native_artist: str) -> bool:
    if not raw_title:
        return True
    context = f"{raw_title} {uploader}"
    norm_ctx = f" {normalize(context)} "
    norm_track = normalize(native_track)
    norm_artist = normalize(_primary_artist(native_artist))
    track_ok = not norm_track or f" {norm_track} " in norm_ctx or _text_score(native_track, raw_title) >= 0.75
    artist_ok = not norm_artist or f" {norm_artist} " in norm_ctx or artist_score(native_artist, uploader) >= 0.75
    return track_ok and artist_ok


def from_source(info: dict) -> Track:
    raw_title = clean(info.get("title") or "")
    uploader = UPLOADER_JUNK.sub("", info.get("uploader") or "").strip()
    native_track = clean(info.get("track") or "")
    native_artist = info.get("artist") or ", ".join(info.get("artists") or [])

    if (native_track or native_artist) and _native_tags_match_source(raw_title, uploader, native_track, native_artist):
        title = native_track or raw_title
        artist = native_artist
        album = clean_album(info.get("album") or "")
    else:
        title = raw_title or native_track
        artist = ""
        album = ""

    if not artist:
        parts = SEPARATOR.split(title, maxsplit=1)
        if len(parts) == 2:
            artist, title = parts
        else:
            quoted = QUOTED_TITLE.match(title)
            if quoted:
                artist, title = quoted.group(1).strip(), quoted.group(2).strip()
            else:
                artist = uploader
    return Track(
        source_url=info["webpage_url"],
        title=title,
        artist=artist,
        album=album,
        genre=info.get("genre") or "",
        art_url=info.get("thumbnail") or "",
        duration=int(info.get("duration") or 0),
        size=estimate_size(info),
    )


def _variants(text: str) -> set[str]:
    low = text.lower()
    return {word for word in VARIANT_WORDS if re.search(rf"\b{re.escape(word)}\b", low)}


def _duration_allowed(target: int, candidate: int) -> bool:
    if not target or not candidate:
        return True
    tolerance = max(35, int(target * 0.25))
    return abs(target - candidate) <= tolerance


def _duration_bonus(target: int, candidate: int) -> float:
    if not target or not candidate:
        return 0.0
    diff = abs(target - candidate)
    if diff <= 5:
        return 0.06
    if diff <= 15:
        return 0.03
    return 0.0


def _embedded_in_title_score(raw_title: str, cand_artist: str, cand_title: str) -> float:
    title_tokens = set(normalize(raw_title).split())
    art_tokens = set(normalize(_primary_artist(cand_artist)).split())
    song_tokens = set(normalize(cand_title).split())
    if len(title_tokens) < 2 or not art_tokens or not song_tokens:
        return 0.0
    if not (art_tokens <= title_tokens and song_tokens <= title_tokens):
        return 0.0
    return max(
        _text_score(raw_title, f"{cand_artist} {cand_title}"),
        _text_score(raw_title, f"{cand_title} {cand_artist}"),
    )


def score_candidate(track: Track, title: str, artist: str, album: str = "", duration: int = 0) -> float:
    if not track.title or not title or not artist:
        return 0.0
    if not _duration_allowed(track.duration, duration):
        return 0.0

    t_score = _text_score(track.title, title)
    a_score = artist_score(track.artist, artist) if track.artist else 0.0

    if track.artist and t_score >= SIMILARITY and a_score >= SIMILARITY:
        base = t_score * 0.55 + a_score * 0.45
    elif track.artist and _text_score(track.artist, title) >= 0.88 and artist_score(track.title, artist) >= 0.88:
        # Video title was formatted "Song - Artist" instead of "Artist - Song"
        base = (_text_score(track.artist, title) * 0.55 + artist_score(track.title, artist) * 0.45) * 0.97
    else:
        # Only accept if BOTH the artist and song title are explicitly inside track.title
        embedded = _embedded_in_title_score(track.title, artist, title)
        if embedded < 0.88:
            return 0.0
        base = embedded * 0.95

    src_variants = _variants(f"{track.title} {track.artist}")
    cand_variants = _variants(f"{title} {artist} {album}")
    if cand_variants - src_variants:
        return 0.0
    if src_variants and not (src_variants <= cand_variants):
        base -= 0.15

    base += _duration_bonus(track.duration, duration)

    low_album = album.lower()
    if album and not any(word in low_album for word in COMPILATION_WORDS) and not ALBUM_SUFFIX.search(album):
        base += 0.03
    return base


def _pick_best(candidates: list[tuple[float, dict]]) -> dict | None:
    if not candidates:
        return None
    best_score, best = max(candidates, key=lambda item: item[0])
    return best if best_score >= MIN_MATCH_SCORE else None


def _itunes_search(term: str) -> list[dict]:
    response = session.get(ITUNES_URL, params={"term": term, "entity": "song", "limit": 15}, timeout=12)
    response.raise_for_status()
    return response.json().get("results", [])


def _itunes_candidates(track: Track, results: list[dict]) -> list[tuple[float, dict]]:
    scored = []
    for item in results:
        title = item.get("trackName") or ""
        artist = item.get("artistName") or ""
        raw_album = item.get("collectionName") or ""
        duration = int((item.get("trackTimeMillis") or 0) // 1000)
        score = score_candidate(track, title, artist, raw_album, duration)
        if score >= MIN_MATCH_SCORE:
            scored.append(
                (
                    score,
                    {
                        "title": title,
                        "artist": artist,
                        "album": clean_album(raw_album),
                        "genre": item.get("primaryGenreName") or "",
                        "art_url": (item.get("artworkUrl100") or "").replace("100x100bb", "1200x1200bb"),
                    },
                )
            )
    return scored


def itunes(track: Track) -> dict | None:
    title = clean_query(track.title)
    artist = clean_query(track.artist)
    if not title:
        return None
    term = f"{artist} {title}".strip()
    best = _pick_best(_itunes_candidates(track, _itunes_search(term)))
    if best is not None:
        return best
    if artist and len(normalize(title).split()) >= 2:
        # Only matches if track.title itself contains both the real artist and title
        return _pick_best(_itunes_candidates(track, _itunes_search(title)))
    return None


def _deezer_search(query: str) -> list[dict]:
    response = session.get(DEEZER_URL, params={"q": query, "limit": 15}, timeout=12)
    response.raise_for_status()
    return response.json().get("data", [])


def _deezer_genre(album_id: int | None) -> str:
    if not album_id:
        return ""
    try:
        response = session.get(DEEZER_ALBUM_URL.format(album_id), timeout=8)
        if response.ok:
            genres = (response.json().get("genres") or {}).get("data") or []
            if genres:
                return genres[0].get("name") or ""
    except requests.RequestException:
        pass
    return ""


def _deezer_candidates(track: Track, results: list[dict]) -> list[tuple[float, dict]]:
    scored = []
    for item in results:
        title = item.get("title") or ""
        artist = (item.get("artist") or {}).get("name") or ""
        album_obj = item.get("album") or {}
        raw_album = album_obj.get("title") or ""
        duration = int(item.get("duration") or 0)
        score = score_candidate(track, title, artist, raw_album, duration)
        if score >= MIN_MATCH_SCORE:
            scored.append(
                (
                    score,
                    {
                        "title": title,
                        "artist": artist,
                        "album": clean_album(raw_album),
                        "genre": "",
                        "art_url": album_obj.get("cover_xl") or album_obj.get("cover_big") or "",
                        "_album_id": album_obj.get("id"),
                    },
                )
            )
    return scored


def deezer(track: Track) -> dict | None:
    title = clean_query(track.title)
    artist = clean_query(track.artist)
    if not title:
        return None
    queries = [f'artist:"{artist}" track:"{title}"', f"{artist} {title}"] if artist else [title]
    if artist and len(normalize(title).split()) >= 2:
        queries.append(title)
    best = None
    for query in queries:
        best = _pick_best(_deezer_candidates(track, _deezer_search(query)))
        if best is not None:
            break
    if best is None:
        return None
    album_id = best.pop("_album_id", None)
    if not best["genre"]:
        best["genre"] = _deezer_genre(album_id)
    return best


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
    best, best_rank = {}, -1
    for release in releases:
        rank = 0
        if release.get("status") == "Official":
            ptype = release.get("release-group", {}).get("primary-type", "")
            rank = RELEASE_PRIORITY.get(ptype, 0) + (1 if ptype in RELEASE_PRIORITY else 0)
        if rank > best_rank:
            best, best_rank = release, rank
    return best or (releases[0] if releases else {})


def _cover_url(release_id: str | None) -> str:
    if not release_id:
        return ""
    url = CAA_URL.format(release_id)
    try:
        return url if session.head(url, allow_redirects=True, timeout=10).ok else ""
    except requests.RequestException:
        return ""


def _pick_mb_genre(tags: list[dict]) -> str:
    for tag in sorted(tags, key=lambda t: -t.get("count", 0)):
        name = (tag.get("name") or "").strip()
        low = name.lower()
        if name and low not in JUNK_TAGS and not low.isdigit() and not DECADE_TAG.match(low):
            return name.title()
    return ""


def musicbrainz(track: Track) -> dict | None:
    title = clean_query(track.title)
    artist = clean_query(track.artist)
    if not title or not artist:
        return None
    query = f"recording:{_quote(title)} AND artist:{_quote(artist)}"
    recordings = _throttled_get(MB_URL, query=query, fmt="json", limit=10).json().get("recordings", [])
    scored = []
    for recording in recordings:
        if int(recording.get("score", 0)) < MB_MIN_SCORE:
            continue
        rec_title = recording.get("title") or ""
        rec_artist = "".join(c["name"] + c.get("joinphrase", "") for c in recording.get("artist-credit") or [])
        release = pick_release(recording.get("releases", []))
        album = release.get("title", "")
        duration = int((recording.get("length") or 0) // 1000)
        score = score_candidate(track, rec_title, rec_artist, album, duration)
        if score >= MIN_MATCH_SCORE:
            scored.append((score, (rec_title, rec_artist, release, recording.get("tags", []))))
    best = _pick_best(scored)
    if best is None:
        return None
    rec_title, rec_artist, release, tags = best
    return {
        "title": rec_title,
        "artist": rec_artist,
        "album": clean_album(release.get("title", "")),
        "genre": _pick_mb_genre(tags),
        "art_url": _cover_url(release.get("id")),
    }


PROVIDERS = {"iTunes": itunes, "Deezer": deezer, "MusicBrainz": musicbrainz}
NO_MATCH = "No match"


def enrich(track: Track) -> Track:
    found, matched = {}, []
    for name, provider in PROVIDERS.items():
        if all(found.get(field) for field in ENRICH_FIELDS):
            break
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
