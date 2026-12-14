import os
import re
import shutil
from pathlib import Path

from core.models import Track

UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
MAX_NAME = 150
PRUNE_LEVELS = 2
UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}
SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([KMGT]?)B?\s*$", re.I)


def parse_size(text: str) -> int | None:
    match = SIZE_RE.match(text)
    if not match:
        return None
    return int(float(match.group(1)) * UNITS[match.group(2).upper()])


def human_size(size: int) -> str:
    for unit in ("B", "K", "M", "G"):
        if size < 1024:
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}T"


def safe(name: str, fallback: str) -> str:
    cleaned = UNSAFE.sub("_", name).strip(" .")[:MAX_NAME].strip(" .")
    return cleaned or fallback


def library_root(root: Path, library: str) -> Path:
    return root / safe(library, "library")


def video_root(root: Path, username: str) -> Path:
    return root / safe(username, "user")


def target(root: Path, track: Track, suffix: str) -> Path:
    return (
        root
        / safe(track.artist, "Unknown Artist")
        / safe(track.album, "Singles")
        / f"{safe(track.title, 'Untitled')}{suffix}"
    )


def staging(root: Path) -> Path:
    path = root / ".incoming"
    path.mkdir(parents=True, exist_ok=True)
    (path / ".ndignore").touch()
    return path


def unique_path(dest: Path) -> Path:
    if not dest.exists():
        return dest
    n = 2
    while True:
        candidate = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def commit(src: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest = unique_path(dest)
    os.replace(src, dest)
    return dest


def remove(path: Path, levels: int = PRUNE_LEVELS) -> None:
    path.unlink(missing_ok=True)
    for parent in list(path.parents)[:levels]:
        try:
            parent.rmdir()
        except OSError:
            break


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
