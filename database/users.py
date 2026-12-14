from dataclasses import dataclass

from database import db

ADMIN = "admin"
PRIVILEGED = "privileged"
BASIC = "basic"

COLUMNS = (
    "id, telegram_id, name, role, quota_bytes, limit_count, limit_seconds, created_at, revoked_at, halted_until, "
    "video_enabled, video_max_bytes, video_quota_bytes, video_lease_seconds, audio_max_bytes, audio_quota_bytes, "
    "purged_at, jellyfin_id, jellyfin_video_id"
)
ACTIVE_SQL = "(revoked_at IS NULL OR halted_until <= CURRENT_TIMESTAMP)"


@dataclass
class User:
    id: int
    telegram_id: int
    name: str
    role: str
    quota_bytes: int | None
    limit_count: int | None
    limit_seconds: int | None
    created_at: str
    revoked_at: str | None
    halted_until: str | None = None
    video_enabled: int = 0
    video_max_bytes: int | None = None
    video_quota_bytes: int | None = None
    video_lease_seconds: int | None = None
    audio_max_bytes: int | None = None
    audio_quota_bytes: int | None = None
    purged_at: str | None = None
    jellyfin_id: str | None = None
    jellyfin_video_id: str | None = None

    @property
    def active(self) -> bool:
        return self.revoked_at is None or (self.halted_until is not None and self.halted_until <= db.now())

    @property
    def admin(self) -> bool:
        return self.role == ADMIN


def _one(where: str, *params) -> User | None:
    row = db.one(f"SELECT {COLUMNS} FROM users {where}", *params)
    return User(**dict(row)) if row else None


def create(telegram_id: int, name: str, role: str) -> User:
    return get(db.execute("INSERT INTO users (telegram_id, name, role) VALUES (?, ?, ?)", telegram_id, name, role))


def get(user_id: int) -> User | None:
    return _one("WHERE id = ?", user_id)


def by_telegram(telegram_id: int) -> User | None:
    return _one("WHERE telegram_id = ?", telegram_id)


def by_name(name: str) -> User | None:
    return _one("WHERE name = ?", name)


def find(ref: str) -> User | None:
    user_id = db.as_id(ref)
    return get(user_id) if user_id else None


def active() -> list[User]:
    return [User(**dict(row)) for row in db.many(f"SELECT {COLUMNS} FROM users WHERE {ACTIVE_SQL}")]


def everyone() -> list[User]:
    return [User(**dict(row)) for row in db.many(f"SELECT {COLUMNS} FROM users")]


def set_jellyfin_id(user: User, jellyfin_id: str | None) -> None:
    user.jellyfin_id = jellyfin_id
    db.execute("UPDATE users SET jellyfin_id = ? WHERE id = ?", jellyfin_id, user.id)


def set_jellyfin_video_id(user: User, jellyfin_id: str | None) -> None:
    user.jellyfin_video_id = jellyfin_id
    db.execute("UPDATE users SET jellyfin_video_id = ? WHERE id = ?", jellyfin_id, user.id)


def by_jellyfin_id(jellyfin_id: str) -> User | None:
    return _one("WHERE jellyfin_id = ?", jellyfin_id)


def purge(user: User) -> None:
    db.execute(
        "UPDATE users SET revoked_at = CURRENT_TIMESTAMP, halted_until = NULL, purged_at = CURRENT_TIMESTAMP WHERE id = ?",
        user.id,
    )


def revoke(user: User, until: str | None = None) -> None:
    db.execute("UPDATE users SET revoked_at = CURRENT_TIMESTAMP, halted_until = ? WHERE id = ?", until, user.id)


def set_quota(user: User, quota_bytes: int | None) -> None:
    db.execute("UPDATE users SET quota_bytes = ? WHERE id = ?", quota_bytes, user.id)


def set_limit(user: User, count: int | None, seconds: int | None) -> None:
    db.execute("UPDATE users SET limit_count = ?, limit_seconds = ? WHERE id = ?", count, seconds, user.id)


def set_fields(user: User, **columns) -> None:
    assignments = ", ".join(f"{key} = ?" for key in columns)
    db.execute(f"UPDATE users SET {assignments} WHERE id = ?", *columns.values(), user.id)


set_video = set_fields


def set_role(user: User, role: str) -> None:
    db.execute("UPDATE users SET role = ? WHERE id = ?", role, user.id)


def reactivate(user: User, role: str) -> User:
    db.execute("UPDATE users SET role = ?, revoked_at = NULL, halted_until = NULL, purged_at = NULL WHERE id = ?", role, user.id)
    return get(user.id)
