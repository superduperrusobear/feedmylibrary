from database import db

MAX_SIZE = "max_size"
VIDEO_LEASE = "video_lease"
EXTRA_FORMATS = "extra_formats"


def get(key: str) -> str | None:
    row = db.one("SELECT value FROM settings WHERE key = ?", key)
    return row["value"] if row else None


def put(key: str, value: str | None) -> None:
    if value is None:
        db.execute("DELETE FROM settings WHERE key = ?", key)
        return
    db.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        key,
        value,
    )
