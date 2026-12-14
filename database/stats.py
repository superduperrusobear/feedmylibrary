import json

from core.models import Track
from database import db
from database.users import ACTIVE_SQL

DOWNLOADED = "j.status IN ('saved', 'deleted')"


def server() -> dict:
    totals = dict(
        db.one(
            "SELECT "
            f"(SELECT COUNT(*) FROM users WHERE {ACTIVE_SQL}) AS users, "
            "(SELECT COUNT(*) FROM libraries WHERE deleted_at IS NULL) AS libraries, "
            "(SELECT COUNT(*) FROM jobs WHERE status = 'saved') AS songs, "
            f"(SELECT COUNT(*) FROM jobs j WHERE {DOWNLOADED}) AS downloads, "
            "(SELECT COALESCE(SUM(size), 0) FROM jobs WHERE status = 'saved') "
            "+ (SELECT COALESCE(SUM(size), 0) FROM videos WHERE status = 'stored') AS storage, "
            f"(SELECT COUNT(*) FROM users WHERE limit_count IS NOT NULL AND {ACTIVE_SQL}) AS limited, "
            "(SELECT name FROM users WHERE role = 'admin' ORDER BY id LIMIT 1) AS admin"
        )
    )
    last = db.one(
        f"SELECT j.track, COALESCE(j.saved_at, j.updated_at) AS at, u.name FROM jobs j "
        f"JOIN users u ON u.id = j.user_id WHERE {DOWNLOADED} ORDER BY at DESC, j.id DESC LIMIT 1"
    )
    totals["last"] = {"track": Track(**json.loads(last["track"])), "at": last["at"], "user": last["name"]} if last else None
    return totals
