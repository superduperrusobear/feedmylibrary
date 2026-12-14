from dataclasses import dataclass

from database import db

STORED = "stored"
EXPIRED = "expired"
DELETED = "deleted"

COLUMNS = "id, user_id, title, source_url, path, size, status, expires_at, created_at"


@dataclass
class Video:
    id: int
    user_id: int
    title: str
    source_url: str
    path: str
    size: int
    status: str
    expires_at: str | None
    created_at: str


def _many(where: str, *params) -> list[Video]:
    return [Video(**dict(row)) for row in db.many(f"SELECT {COLUMNS} FROM videos WHERE {where}", *params)]


def create(user_id: int, title: str, source_url: str, path: str, size: int, expires_at: str | None) -> Video:
    return get(
        db.execute(
            "INSERT INTO videos (user_id, title, source_url, path, size, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            user_id,
            title,
            source_url,
            path,
            size,
            expires_at,
        )
    )


def get(video_id: int) -> Video | None:
    found = _many("id = ?", video_id)
    return found[0] if found else None


def stored_for(user_id: int) -> list[Video]:
    return _many("user_id = ? AND status = ? ORDER BY id DESC", user_id, STORED)


def expired() -> list[Video]:
    return _many("status = ? AND expires_at IS NOT NULL AND expires_at <= ?", STORED, db.now())


def set_status(video: Video, status: str) -> None:
    video.status = status
    db.execute("UPDATE videos SET status = ? WHERE id = ?", status, video.id)


def used_bytes(user_id: int) -> int:
    row = db.one("SELECT COALESCE(SUM(size), 0) AS used FROM videos WHERE user_id = ? AND status = ?", user_id, STORED)
    return row["used"]
