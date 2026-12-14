import os
from pathlib import Path

import config
from core import storage
from core import videos as core_videos
from database import libraries, users

PROBE_FILE = ".write-test"


def roots() -> dict[str, Path]:
    return {
        "music": config.LIBRARY_ROOT,
        "videos": config.VIDEO_ROOT,
        "database": config.DB_PATH.parent,
    }


def jellyfin_paths() -> dict[str, str]:
    return {"jellyfin music": config.JELLYFIN_MUSIC_PATH, "jellyfin videos": config.JELLYFIN_VIDEO_PATH}


def mapping() -> list[tuple[str, str]]:
    rows = [(name, str(path.resolve())) for name, path in roots().items()]
    rows += list(jellyfin_paths().items())
    return rows


def _writable(path: Path) -> bool:
    probe = path / PROBE_FILE
    try:
        probe.write_text("ok")
        probe.unlink()
        return True
    except OSError:
        return False


def problems() -> list[str]:
    found = []
    for name, path in roots().items():
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            found.append(f"{name}: cannot create {path} ({e.strerror})")
            continue
        if not _writable(path):
            found.append(f"{name}: {path} is not writable by uid {os.getuid() if hasattr(os, 'getuid') else '?'}")
    if config.jellyfin_enabled():
        for name, value in jellyfin_paths().items():
            if not value.startswith("/") or ":" in value:
                found.append(f"{name}: {value!r} must be a plain absolute path as jellyfin sees it, like /media/music")
    return found


def repair() -> int:
    created = 0
    targets = [storage.library_root(config.LIBRARY_ROOT, library.name) for library in libraries.live()]
    targets += [storage.video_root(config.VIDEO_ROOT, user.name) for user in core_videos.video_users(users.everyone())]
    targets += [storage.staging(config.LIBRARY_ROOT), storage.staging(config.VIDEO_ROOT)]
    for path in targets:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created += 1
    return created


def clean_staging() -> int:
    removed = 0
    for root in (config.LIBRARY_ROOT, config.VIDEO_ROOT):
        incoming = root / ".incoming"
        if not incoming.is_dir():
            continue
        for item in incoming.iterdir():
            if item.name == ".ndignore":
                continue
            if item.is_dir():
                storage.remove_tree(item)
            else:
                item.unlink(missing_ok=True)
            removed += 1
    return removed
