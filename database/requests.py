from dataclasses import dataclass

from database import db

PENDING = "pending"
ALLOWED = "allowed"
DENIED = "denied"

COLUMNS = "id, library_id, user_id, status"


@dataclass
class PushRequest:
    id: int
    library_id: int
    user_id: int
    status: str


def _one(where: str, *params) -> PushRequest | None:
    row = db.one(f"SELECT {COLUMNS} FROM push_requests WHERE {where}", *params)
    return PushRequest(**dict(row)) if row else None


def create(library_id: int, user_id: int) -> PushRequest:
    return get(db.execute("INSERT INTO push_requests (library_id, user_id) VALUES (?, ?)", library_id, user_id))


def get(request_id: int) -> PushRequest | None:
    return _one("id = ?", request_id)


def pending(library_id: int, user_id: int) -> PushRequest | None:
    return _one("library_id = ? AND user_id = ? AND status = ?", library_id, user_id, PENDING)


def decide(request: PushRequest, status: str) -> None:
    request.status = status
    db.execute("UPDATE push_requests SET status = ?, decided_at = CURRENT_TIMESTAMP WHERE id = ?", status, request.id)
