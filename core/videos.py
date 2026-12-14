from dataclasses import dataclass
from pathlib import Path

import config
from core import accounts, downloader, metadata, probe, storage
from core.errors import NO_PERMISSION, AppError, stage
from database import audit, db, settings, users, videos
from database.users import User
from database.videos import Video

INFINITE = -1
NO_LEASE = 0
DEFAULT_LEASE_SECONDS = 4 * 3600
INFINITE_WORDS = ("inf", "infinite", "forever")
DEFAULT_WORD = "default"


@dataclass
class Fetched:
    title: str
    path: Path
    video: Video | None


def parse_lease(text: str) -> int | None:
    return INFINITE if text.lower() in INFINITE_WORDS else accounts.parse_duration(text)


def lease_label(seconds: int) -> str:
    if seconds == INFINITE:
        return "inf"
    return accounts.window_label(seconds) if seconds else "none"


def default_lease() -> int:
    value = settings.get(settings.VIDEO_LEASE)
    return int(value) if value is not None else DEFAULT_LEASE_SECONDS


def set_default_lease(admin: User, text: str | None) -> int:
    lease = NO_LEASE if text is None else parse_lease(text)
    if lease is None:
        raise AppError("usage: /lease 4h, /lease inf, or /lease no")
    settings.put(settings.VIDEO_LEASE, str(lease))
    audit.log(admin.id, audit.LEASE, f"default {lease_label(lease)}")
    return lease


def allowed(user: User) -> bool:
    return user.admin or bool(user.video_enabled)


def video_users(everyone: list[User]) -> list[User]:
    return [user for user in everyone if not user.purged_at and allowed(user)]


def lease_for(user: User) -> int:
    return default_lease() if user.video_lease_seconds is None else user.video_lease_seconds


def _require_size(user: User, size: int) -> None:
    if user.video_max_bytes and size > user.video_max_bytes:
        raise AppError(f"video too large {storage.human_size(size)}, max {storage.human_size(user.video_max_bytes)}")


def _target_path(user: User, info: dict, suffix: str) -> Path:
    title = storage.safe(info.get("title") or "", "video")
    return storage.video_root(config.VIDEO_ROOT, user.name) / f"{title} [{info.get('id', 'x')}]{suffix}"


def fetch(user: User, url: str) -> Fetched:
    user = users.get(user.id)
    if user is None or not user.active or not allowed(user):
        raise AppError(NO_PERMISSION)
    accounts.require_limit(user)
    with stage("probe"):
        info = probe.probe(url, probe.VIDEO_FORMAT)
    estimate = metadata.estimate_size(info)
    _require_size(user, estimate)
    accounts.require_quota(user, estimate, media="video")
    caps = [c for c in (user.video_max_bytes, accounts.remaining_quota(user, "video")) if c is not None]
    cap = min(caps) if caps else None
    with stage("download"):
        staging = storage.staging(config.VIDEO_ROOT)
        path = downloader.download_video(url, staging, max_filesize=cap) if cap is not None else downloader.download_video(url, staging)
    size = path.stat().st_size
    try:
        _require_size(user, size)
        accounts.require_quota(user, size, media="video")
    except AppError:
        path.unlink(missing_ok=True)
        raise
    title = info.get("title") or "video"
    lease = lease_for(user)
    if lease == NO_LEASE:
        audit.log(user.id, audit.VIDEO, f"{title} (not kept)")
        return Fetched(title, path, None)
    dest = storage.commit(path, _target_path(user, info, path.suffix))
    expires_at = None if lease == INFINITE else db.ahead(lease)
    video = videos.create(user.id, title, url, str(dest), size, expires_at)
    audit.log(user.id, audit.VIDEO, f"#{video.id} {title} lease {lease_label(lease)}")
    audit.mark_video_dirty(user.id)
    return Fetched(title, dest, video)


def owned(user: User, video_id: int) -> Video:
    video = videos.get(video_id)
    if video is None or video.user_id != user.id or video.status != videos.STORED:
        raise AppError("video not found")
    return video


def delete(user: User, video_id: int) -> Video:
    video = owned(user, video_id)
    accounts.remove_video(video, videos.DELETED)
    audit.log(user.id, audit.VIDEO_DELETE, f"#{video.id} {video.title}")
    audit.mark_video_dirty(user.id)
    return video


def sweep() -> int:
    expired = videos.expired()
    for video in expired:
        accounts.remove_video(video, videos.EXPIRED)
        audit.log(video.user_id, audit.VIDEO_EXPIRE, f"#{video.id} {video.title}")
        audit.mark_video_dirty(video.user_id)
    return len(expired)


def set_access(admin: User, target: User | None, negate: bool, params: list[str]) -> None:
    target = accounts.require_target(admin, target, allow_admin=True)
    words = [word.lower() for word in params]
    if negate and words:
        raise AppError("usage: /u <id> v, no v, v 50M, v no limit, v quota 500M, v no quota, v lease 15d, v no lease")
    if not words:
        users.set_video(target, video_enabled=int(not negate))
        detail = "off" if negate else "on"
    elif words in (["no", "limit"], ["limit", "no"]):
        users.set_video(target, video_max_bytes=None)
        detail = "no limit"
    elif words in (["no", "quota"], ["quota", "no"]):
        users.set_video(target, video_quota_bytes=None)
        detail = "no quota"
    elif words in (["no", "lease"], ["lease", "no"]):
        users.set_video(target, video_lease_seconds=NO_LEASE)
        detail = "no lease"
    elif words[0] == "quota":
        size = storage.parse_size("".join(words[1:])) if len(words) > 1 else None
        if not size:
            raise AppError("usage: /u <id> v quota 500M, or v no quota")
        users.set_video(target, video_quota_bytes=size)
        detail = f"quota {storage.human_size(size)}"
    elif words[0] == "limit":
        size = storage.parse_size("".join(words[1:])) if len(words) > 1 else None
        if not size:
            raise AppError("usage: /u <id> v 50M, or v no limit")
        users.set_video(target, video_max_bytes=size)
        detail = f"limit {storage.human_size(size)}"
    elif words[:1] == ["lease"] and len(words) == 2:
        lease = None if words[1] == DEFAULT_WORD else parse_lease(words[1])
        if lease is None and words[1] != DEFAULT_WORD:
            raise AppError("usage: /u <id> v lease 15d, inf, or default")
        users.set_video(target, video_lease_seconds=lease)
        detail = f"lease {words[1]}"
    elif storage.parse_size("".join(words)):
        size = storage.parse_size("".join(words))
        users.set_video(target, video_max_bytes=size)
        detail = f"limit {storage.human_size(size)}"
    else:
        raise AppError("usage: /u <id> v, no v, v 50M, v no limit, v quota 500M, v no quota, v lease 15d, v no lease")
    audit.log(admin.id, audit.VIDEO_ACCESS, f"{target.name}: {detail}")
