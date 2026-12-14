import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config

SCHEMA = Path(__file__).with_name("schema.sql").read_text()
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_ID = 2**63 - 1
MIGRATIONS = (
    ("users", "limit_count", "INTEGER"),
    ("users", "limit_seconds", "INTEGER"),
    ("jobs", "saved_at", "TEXT"),
    ("users", "halted_until", "TEXT"),
    ("users", "video_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "video_max_bytes", "INTEGER"),
    ("users", "video_quota_bytes", "INTEGER"),
    ("users", "video_lease_seconds", "INTEGER"),
    ("users", "audio_max_bytes", "INTEGER"),
    ("users", "audio_quota_bytes", "INTEGER"),
    ("users", "purged_at", "TEXT"),
    ("users", "jellyfin_id", "TEXT"),
    ("users", "jellyfin_video_id", "TEXT"),
    ("libraries", "jellyfin_id", "TEXT"),
)


@contextmanager
def connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, kind in MIGRATIONS:
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


def init() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _migrate(conn)


def execute(sql: str, *params) -> int:
    with connect() as conn:
        return conn.execute(sql, params).lastrowid


def one(sql: str, *params) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute(sql, params).fetchone()


def many(sql: str, *params) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def ago(seconds: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime(TIME_FORMAT)


def ahead(seconds: int) -> str:
    return ago(-seconds)


def now() -> str:
    return ago(0)


def as_id(text: str) -> int | None:
    text = text.lstrip("#@")
    return int(text) if text.isdigit() and int(text) <= MAX_ID else None


def placeholders(values) -> str:
    return ", ".join("?" * len(values))
