import hashlib
import secrets
import sqlite3

from database import db

TOKEN_BYTES = 9
SECONDS_PER_DAY = 86400


def _hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def create(role: str, created_by: int, days: int) -> tuple[str, str]:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    expires_at = db.ahead(days * SECONDS_PER_DAY)
    db.execute(
        "INSERT INTO invites (token_hash, role, created_by, expires_at) VALUES (?, ?, ?, ?)",
        _hash(token),
        role,
        created_by,
        expires_at,
    )
    return token, expires_at


def find_valid(token: str) -> sqlite3.Row | None:
    return db.one(
        "SELECT id, role FROM invites WHERE token_hash = ? AND used_by IS NULL AND expires_at > ?",
        _hash(token),
        db.now(),
    )


def mark_used(invite_id: int, user_id: int) -> None:
    db.execute("UPDATE invites SET used_by = ?, used_at = CURRENT_TIMESTAMP WHERE id = ?", user_id, invite_id)
