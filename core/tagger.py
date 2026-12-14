import base64
from pathlib import Path

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, TALB, TCON, TIT2, TPE1, TPE2
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from core.models import Track

MP4_KEYS = {"artist": "\xa9ART", "title": "\xa9nam", "album": "\xa9alb", "genre": "\xa9gen", "albumartist": "aART"}
ID3_FRAMES = {"artist": TPE1, "title": TIT2, "album": TALB, "genre": TCON, "albumartist": TPE2}


def _values(track: Track) -> dict[str, str]:
    values = {
        "artist": track.artist,
        "title": track.title,
        "album": track.album,
        "genre": track.genre,
        "albumartist": track.artist,
    }
    return {k: v for k, v in values.items() if v}


def _picture(art: bytes) -> Picture:
    picture = Picture()
    picture.type = 3
    picture.mime = "image/jpeg"
    picture.data = art
    return picture


def _tag_mp4(audio, values: dict[str, str], art: bytes | None) -> None:
    for key, value in values.items():
        audio[MP4_KEYS[key]] = [value]
    if art:
        audio["covr"] = [MP4Cover(art, imageformat=MP4Cover.FORMAT_JPEG)]


def _tag_vorbis(audio, values: dict[str, str], art: bytes | None) -> None:
    for key, value in values.items():
        audio[key] = [value]
    if art:
        audio["metadata_block_picture"] = [base64.b64encode(_picture(art).write()).decode()]


def _tag_flac(audio, values: dict[str, str], art: bytes | None) -> None:
    for key, value in values.items():
        audio[key] = [value]
    if art:
        audio.clear_pictures()
        audio.add_picture(_picture(art))


def _tag_mp3(audio, values: dict[str, str], art: bytes | None) -> None:
    if audio.tags is None:
        audio.add_tags()
    for key, value in values.items():
        audio.tags.add(ID3_FRAMES[key](encoding=3, text=value))
    if art:
        audio.tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=art))


TAGGERS = {MP4: _tag_mp4, OggOpus: _tag_vorbis, OggVorbis: _tag_vorbis, FLAC: _tag_flac, MP3: _tag_mp3}


def tag(path: Path, track: Track, art: bytes | None) -> None:
    audio = mutagen.File(path)
    tagger = TAGGERS.get(type(audio))
    if tagger is None:
        raise ValueError(f"unsupported file: {path.name}")
    tagger(audio, _values(track), art)
    audio.save()
