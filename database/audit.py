import threading

from database import db

SAVE = "save"
DELETE = "delete"
INVITE = "invite"
JOIN = "join"
HALT = "halt"
RESUME = "resume"
QUOTA = "quota"
PURGE = "purge"
CREATE_LIBRARY = "create-lib"
DELETE_LIBRARY = "delete-lib"
EMPTY_LIBRARY = "empty-lib"
KICK = "kick"
REMOVE_MEMBER = "remove-member"
LIMIT = "limit"
ROLE = "role"
MAX = "max"
APPROVE = "approve"
REJECT = "reject"
VIDEO = "video"
VIDEO_DELETE = "video-delete"
VIDEO_EXPIRE = "video-expire"
VIDEO_ACCESS = "video-access"
LEASE = "lease"
FORMATS = "formats"
JELLYFIN_LINK = "jellyfin-link"
JELLYFIN_UNLINK = "jellyfin-unlink"
VISIBILITY = "visibility"
SUBSCRIBE = "sub"
UNSUBSCRIBE = "unsub"
REQUEST = "request"
ALLOW = "allow"
DENY = "deny"


changed = threading.Event()


def log(user_id: int, action: str, target: str = "") -> None:
    db.execute("INSERT INTO audit_log (user_id, action, target) VALUES (?, ?, ?)", user_id, action, target)
    changed.set()


def recent(limit: int, user_id: int | None = None) -> list[dict]:
    where = "WHERE a.user_id = ?" if user_id else ""
    params = (user_id,) if user_id else ()
    rows = db.many(
        f"SELECT a.created_at, u.name, a.action, a.target FROM audit_log a "
        f"LEFT JOIN users u ON u.id = a.user_id {where} ORDER BY a.id DESC LIMIT ?",
        *params,
        limit,
    )
    return [dict(row) for row in rows]
