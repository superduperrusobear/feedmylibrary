from dataclasses import replace
from pathlib import Path

import config
from core import artwork, downloader, metadata, probe, storage, tagger
from core.errors import stage
from core.models import Track


def prepare(url: str, overrides: dict[str, str] | None = None) -> Track:
    overrides = overrides or {}
    with stage("probe"):
        info = probe.probe(url)
    track = replace(metadata.from_source(info), **overrides)
    return replace(metadata.enrich(track), **overrides)


def cover(track: Track) -> bytes:
    return (artwork.fetch(track.art_url) if track.art_url else None) or artwork.placeholder()


def save(track: Track, library: str, max_filesize: int | None = None) -> Path:
    art = artwork.fetch(track.art_url) if track.art_url else None
    with stage("download"):
        native = downloader.download(track.source_url, storage.staging(config.LIBRARY_ROOT), max_filesize=max_filesize)
    try:
        with stage("save"):
            tagger.tag(native, track, art)
            dest = storage.target(storage.library_root(config.LIBRARY_ROOT, library), track, native.suffix)
            return storage.commit(native, dest)
    finally:
        native.unlink(missing_ok=True)
