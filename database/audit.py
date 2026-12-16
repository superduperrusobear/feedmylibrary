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
AUDIO_ACCESS = "audio-access"
COOKIES = "cookies"
LEASE = "lease"
VISIBILITY = "visibility"
SUBSCRIBE = "sub"
UNSUBSCRIBE = "unsub"
REQUEST = "request"
ALLOW = "allow"
DENY = "deny"

SYNC_ACTIONS = {
    JOIN,
    HALT,
    RESUME,
    PURGE,
    CREATE_LIBRARY,
    DELETE_LIBRARY,
    SUBSCRIBE,
    UNSUBSCRIBE,
    ALLOW,
    REMOVE_MEMBER,
    VIDEO_ACCESS,
}

changed = threading.Event()
_dirty_lock = threading.Lock()
_dirty_libraries: set[int] = set()
_dirty_videos: set[int] = set()


def log(user_id: int, action: str, target: str = "") -> None:
    db.execute("INSERT INTO audit_log (user_id, action, target) VALUES (?, ?, ?)", user_id, action, target)
    if action in SYNC_ACTIONS:
        changed.set()


def mark_library_dirty(library_id: int) -> None:
    with _dirty_lock:
        _dirty_libraries.add(library_id)


def mark_video_dirty(user_id: int) -> None:
    with _dirty_lock:
        _dirty_videos.add(user_id)


def take_dirty() -> tuple[set[int], set[int]]:
    with _dirty_lock:
        libs, vids = set(_dirty_libraries), set(_dirty_videos)
        _dirty_libraries.clear()
        _dirty_videos.clear()
        return libs, vids


def count_since(user_id: int, action: str, since: str) -> int:
    return db.one("SELECT COUNT(*) AS n FROM audit_log WHERE user_id = ? AND action = ? AND created_at >= ?", user_id, action, since)["n"]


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
