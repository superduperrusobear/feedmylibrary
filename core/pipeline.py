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


def library_roots(library: str) -> list[Path]:
    bases = [config.LIBRARY_ROOT, *(config.VERSIONS_ROOT / fmt for fmt in downloader.CODECS)]
    return [storage.library_root(base, library) for base in bases]


def _publish(file: Path, root: Path, track: Track, art: bytes | None) -> Path:
    tagger.tag(file, track, art)
    return storage.commit(file, storage.target(root, track, file.suffix))


def save(track: Track, library: str, formats: tuple[str, ...] = ()) -> list[Path]:
    art = artwork.fetch(track.art_url) if track.art_url else None
    with stage("download"):
        native = downloader.download(track.source_url, storage.staging(config.LIBRARY_ROOT))
    outputs = [(native, storage.library_root(config.LIBRARY_ROOT, library))]
    try:
        for fmt in formats:
            if native.suffix == f".{fmt}":
                continue
            base = config.VERSIONS_ROOT / fmt
            with stage("transcode"):
                file = downloader.transcode(native, fmt, storage.staging(base) / f"{native.stem}.{fmt}")
            outputs.append((file, storage.library_root(base, library)))
        with stage("save"):
            return [_publish(file, root, track, art) for file, root in outputs]
    finally:
        for file, _ in outputs:
            file.unlink(missing_ok=True)
