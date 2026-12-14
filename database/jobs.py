import json
from dataclasses import asdict, dataclass
from pathlib import Path

from core.models import Track
from database import db

PENDING = "pending"
SAVING = "saving"
SAVED = "saved"
FAILED = "failed"
CANCELLED = "cancelled"
DELETED = "deleted"
REVIEW = "review"
OPEN = (PENDING, FAILED)

COLUMNS = "id, user_id, library_id, chat_id, message_id, track, status, paths"


@dataclass
class Job:
    id: int
    user_id: int
    library_id: int
    chat_id: int
    message_id: int | None
    track: Track
    status: str
    paths: list[str]

    @property
    def open(self) -> bool:
        return self.status in OPEN


def _job(row) -> Job | None:
    if row is None:
        return None
    data = dict(row)
    return Job(**{**data, "track": Track(**json.loads(data["track"])), "paths": json.loads(data["paths"])})


def _one(where: str, *params) -> Job | None:
    return _job(db.one(f"SELECT {COLUMNS} FROM jobs {where}", *params))


def _update(job_id: int, **columns) -> None:
    assignments = ", ".join(f"{key} = ?" for key in columns)
    db.execute(f"UPDATE jobs SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = ?", *columns.values(), job_id)


def create(user_id: int, library_id: int, chat_id: int, track: Track) -> Job:
    job_id = db.execute(
        "INSERT INTO jobs (user_id, library_id, chat_id, track) VALUES (?, ?, ?, ?)",
        user_id,
        library_id,
        chat_id,
        json.dumps(asdict(track)),
    )
    return get(job_id)


def get(job_id: int) -> Job | None:
    return _one("WHERE id = ?", job_id)


def by_message(chat_id: int, message_id: int) -> Job | None:
    return _one("WHERE chat_id = ? AND message_id = ?", chat_id, message_id)


def latest_open(user_id: int) -> Job | None:
    return _one(f"WHERE user_id = ? AND status IN ({db.placeholders(OPEN)}) ORDER BY id DESC LIMIT 1", user_id, *OPEN)


def _saved(column: str, value: int) -> list[Job]:
    return [_job(row) for row in db.many(f"SELECT {COLUMNS} FROM jobs WHERE {column} = ? AND status = ?", value, SAVED)]


def saved_by_user(user_id: int) -> list[Job]:
    return _saved("user_id", user_id)


def saved_in_library(library_id: int) -> list[Job]:
    return _saved("library_id", library_id)


def set_track(job: Job, track: Track) -> None:
    job.track = track
    _update(job.id, track=json.dumps(asdict(track)))


def set_library(job: Job, library_id: int) -> None:
    job.library_id = library_id
    _update(job.id, library_id=library_id)


def set_status(job: Job, status: str, error: str | None = None) -> None:
    job.status = status
    _update(job.id, status=status, error=error)


def claim_saving(job: Job, reviewed: bool = False) -> bool:
    allowed = (REVIEW,) if reviewed else OPEN
    with db.connect() as conn:
        cur = conn.execute(
            f"UPDATE jobs SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status IN ({db.placeholders(allowed)})",
            (SAVING, job.id, *allowed),
        )
        if cur.rowcount:
            job.status = SAVING
            return True
        return False


def reset_stuck() -> None:
    db.execute("UPDATE jobs SET status = ?, error = ?, updated_at = CURRENT_TIMESTAMP WHERE status = ?", FAILED, "interrupted", SAVING)


def set_message(job: Job, message_id: int) -> None:
    job.message_id = message_id
    _update(job.id, message_id=message_id)


def set_saved(job: Job, paths: list[Path]) -> None:
    job.status, job.paths = SAVED, [str(p) for p in paths]
    size = sum(p.stat().st_size for p in paths if p.exists())
    _update(job.id, status=SAVED, paths=json.dumps(job.paths), size=size, error=None, saved_at=db.now())


def downloads_since(user_id: int, since: str) -> int:
    return db.one("SELECT COUNT(*) AS n FROM jobs WHERE user_id = ? AND saved_at >= ?", user_id, since)["n"]


def used_bytes(user_id: int) -> int:
    return db.one("SELECT COALESCE(SUM(size), 0) AS used FROM jobs WHERE user_id = ? AND status = ?", user_id, SAVED)["used"]


def songs(library_ids: list[int], limit: int) -> list[dict]:
    if not library_ids:
        return []
    rows = db.many(
        f"SELECT j.id, j.track, l.name AS library, u.name AS user, j.updated_at FROM jobs j "
        f"JOIN libraries l ON l.id = j.library_id JOIN users u ON u.id = j.user_id "
        f"WHERE j.status = ? AND j.library_id IN ({db.placeholders(library_ids)}) ORDER BY j.id DESC LIMIT ?",
        SAVED,
        *library_ids,
        limit,
    )
    return [{**dict(row), "track": Track(**json.loads(row["track"]))} for row in rows]


def stats(user_id: int | None = None) -> list[dict]:
    where = "WHERE u.id = ?" if user_id else "WHERE u.purged_at IS NULL"
    params = (user_id,) if user_id else ()
    rows = db.many(
        f"SELECT u.id, u.name, u.role, u.revoked_at, u.halted_until, u.purged_at, u.quota_bytes, u.limit_count, u.limit_seconds, "
        f"u.video_enabled, u.video_max_bytes, u.video_quota_bytes, u.video_lease_seconds, "
        f"u.audio_max_bytes, u.audio_quota_bytes, u.jellyfin_id, "
        f"COALESCE(SUM(CASE WHEN j.status = '{SAVED}' THEN j.size END), 0) "
        f"+ (SELECT COALESCE(SUM(v.size), 0) FROM videos v WHERE v.user_id = u.id AND v.status = 'stored') AS used_bytes, "
        f"COUNT(CASE WHEN j.status IN ('{SAVED}', '{DELETED}') THEN 1 END) AS downloads, "
        f"COUNT(CASE WHEN j.status = '{SAVED}' THEN 1 END) AS saved, "
        f"COUNT(CASE WHEN j.status = '{DELETED}' THEN 1 END) AS deleted, "
        f"COUNT(CASE WHEN j.status = '{FAILED}' THEN 1 END) AS failed, "
        f"MAX(j.updated_at) AS last_active "
        f"FROM users u LEFT JOIN jobs j ON j.user_id = u.id {where} GROUP BY u.id ORDER BY u.id",
        *params,
    )
    return [dict(row) for row in rows]
