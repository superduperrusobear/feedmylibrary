from dataclasses import dataclass

from database import db

OWNER = "owner"
CONTRIBUTOR = "contributor"
SUBSCRIBER = "subscriber"
WRITE_ROLES = (OWNER, CONTRIBUTOR)

COLUMNS = "l.id, l.name, l.owner_id, l.public, l.is_default, l.jellyfin_id"
LIVE = "l.deleted_at IS NULL"


@dataclass
class Library:
    id: int
    name: str
    owner_id: int
    public: bool
    is_default: bool
    jellyfin_id: str | None = None


def _library(row) -> Library | None:
    if row is None:
        return None
    return Library(**{**dict(row), "public": bool(row["public"]), "is_default": bool(row["is_default"])})


def _one(where: str, *params) -> Library | None:
    return _library(db.one(f"SELECT {COLUMNS} FROM libraries l WHERE {LIVE} AND {where}", *params))


def create(name: str, owner_id: int, public: bool = False, is_default: bool = False) -> Library:
    library_id = db.execute(
        "INSERT INTO libraries (name, owner_id, public, is_default) VALUES (?, ?, ?, ?)",
        name,
        owner_id,
        int(public),
        int(is_default),
    )
    add_member(library_id, owner_id, OWNER)
    return get(library_id)


def get(library_id: int) -> Library | None:
    return _one("l.id = ?", library_id)


def by_name(name: str) -> Library | None:
    return _one("l.name = ?", name)


def default_for(user_id: int) -> Library | None:
    return _one("l.owner_id = ? AND l.is_default = 1", user_id)


def live() -> list[Library]:
    return [_library(row) for row in db.many(f"SELECT {COLUMNS} FROM libraries l WHERE {LIVE}")]


def owned_by(user_id: int) -> list[Library]:
    return [_library(row) for row in db.many(f"SELECT {COLUMNS} FROM libraries l WHERE {LIVE} AND l.owner_id = ?", user_id)]


def member_ids(user_id: int) -> list[int]:
    rows = db.many(
        f"SELECT l.id FROM libraries l JOIN library_members m ON m.library_id = l.id WHERE {LIVE} AND m.user_id = ?",
        user_id,
    )
    return [row["id"] for row in rows]


def listing(user_id: int) -> list[dict]:
    rows = db.many(
        f"SELECT l.name, u.name AS owner, l.public, m.role, "
        f"(SELECT COUNT(*) FROM jobs j WHERE j.library_id = l.id AND j.status = 'saved') AS songs "
        f"FROM libraries l JOIN users u ON u.id = l.owner_id "
        f"LEFT JOIN library_members m ON m.library_id = l.id AND m.user_id = ? "
        f"WHERE {LIVE} AND (m.role IS NOT NULL OR l.public = 1) "
        f"ORDER BY m.role IS NULL, l.name",
        user_id,
    )
    return [dict(row) for row in rows]


def members(library_id: int) -> list[dict]:
    rows = db.many(
        "SELECT u.name, m.role FROM library_members m JOIN users u ON u.id = m.user_id "
        "WHERE m.library_id = ? ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'contributor' THEN 1 ELSE 2 END, u.name",
        library_id,
    )
    return [dict(row) for row in rows]


def member_role(library_id: int, user_id: int) -> str | None:
    row = db.one("SELECT role FROM library_members WHERE library_id = ? AND user_id = ?", library_id, user_id)
    return row["role"] if row else None


def add_member(library_id: int, user_id: int, role: str) -> None:
    db.execute(
        "INSERT INTO library_members (library_id, user_id, role) VALUES (?, ?, ?) "
        "ON CONFLICT (library_id, user_id) DO UPDATE SET role = excluded.role",
        library_id,
        user_id,
        role,
    )


def remove_member(library_id: int, user_id: int) -> None:
    db.execute("DELETE FROM library_members WHERE library_id = ? AND user_id = ?", library_id, user_id)


def demote_contributor(user_id: int) -> None:
    db.execute("UPDATE library_members SET role = ? WHERE user_id = ? AND role = ?", SUBSCRIBER, user_id, CONTRIBUTOR)


def remove_memberships(user_id: int) -> None:
    db.execute("DELETE FROM library_members WHERE user_id = ?", user_id)


def set_public(library: Library, public: bool) -> None:
    library.public = public
    db.execute("UPDATE libraries SET public = ? WHERE id = ?", int(public), library.id)


def deleted_with_jellyfin() -> list[Library]:
    rows = db.many(f"SELECT {COLUMNS} FROM libraries l WHERE l.deleted_at IS NOT NULL AND l.jellyfin_id IS NOT NULL")
    return [_library(row) for row in rows]


def set_jellyfin_id(library: Library, jellyfin_id: str | None) -> None:
    library.jellyfin_id = jellyfin_id
    db.execute("UPDATE libraries SET jellyfin_id = ? WHERE id = ?", jellyfin_id, library.id)


def delete(library: Library) -> None:
    db.execute("DELETE FROM library_members WHERE library_id = ?", library.id)
    db.execute(
        "UPDATE libraries SET deleted_at = CURRENT_TIMESTAMP, name = name || '#' || id WHERE id = ?",
        library.id,
    )
