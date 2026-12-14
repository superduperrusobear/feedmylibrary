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
        "versions": config.VERSIONS_ROOT,
        "database": config.DB_PATH.parent,
    }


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
    for name, value in jellyfin_paths().items():
        if config.JELLYFIN_URL and config.JELLYFIN_API_KEY and (not value.startswith("/") or ":" in value):
            found.append(f"{name}: {value!r} must be a plain absolute path as jellyfin sees it, like /media/music")
    return found


def jellyfin_paths() -> dict[str, str]:
    return {"jellyfin music": config.JELLYFIN_MUSIC_PATH, "jellyfin videos": config.JELLYFIN_VIDEO_PATH}


def repair() -> int:
    created = 0
    targets = [storage.library_root(config.LIBRARY_ROOT, library.name) for library in libraries.live()]
    targets += [
        config.VIDEO_ROOT / storage.safe(user.name, "user")
        for user in users.everyone()
        if not user.purged_at and core_videos.allowed(user)
    ]
    targets += [storage.staging(config.LIBRARY_ROOT), storage.staging(config.VIDEO_ROOT)]
    for path in targets:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created += 1
    return created
