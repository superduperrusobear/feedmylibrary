import io
import logging
import os
import re
from pathlib import Path

import config
from core.errors import AppError

HEADER = "# Netscape HTTP Cookie File"
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MAX_BYTES = 1024 * 1024

log = logging.getLogger(__name__)


def _cookie_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = raw.strip("\r")
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#HttpOnly_"):
            if len(line.split("\t")) == 7:
                lines.append(line)
            continue
        if stripped.startswith("#"):
            continue
        if len(line.split("\t")) == 7:
            lines.append(line)
    return lines


def files() -> list[Path]:
    found = []
    single = config.cookies_file()
    if single is not None:
        found.append(single)
    if config.COOKIES_DIR.is_dir():
        for path in sorted(config.COOKIES_DIR.glob("*.txt")):
            if path.is_file() and path not in found:
                found.append(path)
    return found


def list_sources() -> list[tuple[str, int]]:
    rows = []
    for path in files():
        try:
            count = len(_cookie_lines(path.read_text(encoding="utf-8", errors="replace")))
            label = path.stem if path.parent == config.COOKIES_DIR else path.name
            rows.append((label, count))
        except OSError as e:
            log.warning("cannot read cookies file %s: %s", path, e)
    return rows


def save_source(name: str, data: bytes) -> tuple[str, int]:
    name = (name or "default").strip().lower()
    if name.endswith(".txt"):
        name = name[:-4]
    if not NAME_RE.match(name):
        raise AppError("cookie name must use letters, digits, - or _ (e.g. /cookies x)")
    if len(data) > MAX_BYTES:
        raise AppError("cookies file is too large (max 1M)")
    lines = _cookie_lines(data.decode("utf-8", errors="replace"))
    if not lines:
        raise AppError("no valid tab-separated Netscape cookies found in file")
    config.COOKIES_DIR.mkdir(parents=True, exist_ok=True)
    dest = config.COOKIES_DIR / f"{name}.txt"
    dest.write_text(HEADER + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return name, len(lines)


def remove_source(name: str | None = None) -> int:
    if name:
        clean = name.strip().lower().removesuffix(".txt")
        targets = []
        if config.COOKIES_DIR.is_dir():
            candidate = config.COOKIES_DIR / f"{clean}.txt"
            if candidate.is_file():
                targets.append(candidate)
        single = config.cookies_file()
        if single is not None and name.strip().lower() in (single.name.lower(), single.stem.lower()):
            targets.append(single)
        if not targets:
            raise AppError(f"cookie source not found: {name}")
    else:
        targets = files()
    for path in targets:
        path.unlink(missing_ok=True)
    return len(targets)


def merged_stream() -> io.StringIO | None:
    collected = []
    for path in files():
        try:
            collected.extend(_cookie_lines(path.read_text(encoding="utf-8", errors="replace")))
        except OSError as e:
            log.warning("cannot read cookies file %s: %s", path, e)
    if not collected:
        return None
    return io.StringIO(HEADER + "\n" + "\n".join(collected) + "\n")
