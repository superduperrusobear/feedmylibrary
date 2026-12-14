import re
from pathlib import Path

import config
from core import pipeline, storage
from core.errors import NO_PERMISSION, AppError
from database import audit, db, invites, jobs, libraries, requests, settings, users, videos
from database.jobs import Job
from database.libraries import OWNER, SUBSCRIBER, WRITE_ROLES, Library
from database.requests import PushRequest
from database.users import ADMIN, BASIC, PRIVILEGED, User

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
NAME_JUNK = re.compile(r"[^A-Za-z0-9_-]")
UNIT_PART = r"(\d*)\s*(weeks?|w|days?|d|hours?|h|minutes?|mins?|m)"
DURATION_RE = re.compile(rf"^(?:{UNIT_PART}\s*)+$", re.I)
UNIT_RE = re.compile(UNIT_PART, re.I)
WINDOWS = (("w", 604800), ("d", 86400), ("h", 3600), ("m", 60))
RECURRING_FLAG = "r"
MAX_INVITE_DAYS = 365
DEFAULT_INVITE_DAYS = 7
VISIBILITY = {"pub": True, "public": True, "priv": False, "private": False}
ROLES = {"basic": BASIC, "priv": PRIVILEGED, "privileged": PRIVILEGED}


class ReviewRequired(AppError):
    def __init__(self, job: Job):
        super().__init__("waiting for admin review")
        self.job = job


class ApprovalRequired(AppError):
    def __init__(self, request: PushRequest, library: Library, owner: User):
        super().__init__(f"waiting for {owner.name} to allow pushes to {library.name}")
        self.request, self.library, self.owner = request, library, owner


def describe(job: Job) -> str:
    library = libraries.get(job.library_id)
    return f"#{job.id} {job.track.artist} - {job.track.title} -> {library.name if library else '?'}"


def _name_taken(name: str) -> bool:
    return bool(users.by_name(name) or libraries.by_name(name))


def _unique_name(base: str) -> str:
    base = NAME_JUNK.sub("", base)[:28] or "user"
    name, n = base, 1
    while _name_taken(name):
        n += 1
        name = f"{base}{n}"
    return name


def _grant(user: User) -> None:
    if libraries.default_for(user.id) is None:
        libraries.create(user.name, user.id, is_default=True)


def register(telegram_id: int, name: str, role: str) -> User:
    user = users.by_telegram(telegram_id)
    user = users.reactivate(user, role) if user else users.create(telegram_id, _unique_name(name), role)
    _grant(user)
    audit.log(user.id, audit.JOIN, role)
    return user


def bootstrap_admin(telegram_id: int, name: str) -> User:
    user = users.by_telegram(telegram_id)
    if user and user.admin and user.active:
        return user
    return register(telegram_id, name, ADMIN)


def join(token: str, telegram_id: int, name: str) -> User:
    existing = users.by_telegram(telegram_id)
    if existing and existing.active:
        raise AppError(f"already registered as {existing.name}")
    invite = invites.find_valid(token)
    if invite is None:
        raise AppError("invalid or expired invite")
    user = register(telegram_id, name, invite["role"])
    invites.mark_used(invite["id"], user.id)
    return user


def create_invite(admin: User, role: str, days: int) -> tuple[str, str]:
    role = ROLES.get(role)
    if role is None or not 1 <= days <= MAX_INVITE_DAYS:
        raise AppError(f"usage: /i basic, /i priv, or /i priv 30 for 30 days (max {MAX_INVITE_DAYS})")
    token, expires_at = invites.create(role, admin.id, days)
    audit.log(admin.id, audit.INVITE, f"{role} until {expires_at}")
    return token, expires_at


def visible_library(user: User, name: str) -> Library:
    library = libraries.by_name(name)
    if library is None or not (library.public or libraries.member_role(library.id, user.id)):
        raise AppError(f"library not found: {name}")
    return library


def _owned_library(user: User, name: str) -> Library:
    library = visible_library(user, name)
    if library.owner_id != user.id:
        raise AppError(NO_PERMISSION)
    return library


def create_library(user: User, name: str, visibility: str = "private") -> Library:
    if user.role == BASIC:
        raise AppError(NO_PERMISSION)
    if visibility not in VISIBILITY or not NAME_RE.match(name):
        raise AppError("usage: /lib <name> new public  (name: letters, digits, - and _)")
    if _name_taken(name):
        raise AppError(f"name taken: {name}")
    library = libraries.create(name, user.id, public=VISIBILITY[visibility])
    audit.log(user.id, audit.CREATE_LIBRARY, name)
    return library


def set_visibility(user: User, name: str, visibility: str) -> Library:
    if visibility not in VISIBILITY:
        raise AppError("usage: /lib <name> public")
    library = _owned_library(user, name)
    libraries.set_public(library, VISIBILITY[visibility])
    audit.log(user.id, audit.VISIBILITY, f"{name} {'public' if library.public else 'private'}")
    return library


def subscribe(user: User, name: str) -> Library:
    library = visible_library(user, name)
    if libraries.member_role(library.id, user.id) is None:
        libraries.add_member(library.id, user.id, SUBSCRIBER)
        audit.log(user.id, audit.SUBSCRIBE, library.name)
    return library


def unsubscribe(user: User, name: str) -> Library:
    library = visible_library(user, name)
    role = libraries.member_role(library.id, user.id)
    if role == OWNER:
        raise AppError(f"you own {library.name}, use /lib {library.name} delete")
    if role is None:
        raise AppError(f"not subscribed to {library.name}")
    libraries.remove_member(library.id, user.id)
    audit.log(user.id, audit.UNSUBSCRIBE, library.name)
    return library


def _remove_song(job: Job) -> None:
    for path in job.paths:
        storage.remove(Path(path))
    jobs.set_status(job, jobs.DELETED)


def _empty_library(library: Library) -> int:
    songs = jobs.saved_in_library(library.id)
    for job in songs:
        _remove_song(job)
    storage.remove_tree(storage.library_root(config.LIBRARY_ROOT, library.name))
    return len(songs)


def _drop_library(library: Library) -> int:
    count = _empty_library(library)
    libraries.delete(library)
    return count


def delete_library(user: User, name: str) -> tuple[Library, int]:
    library = _owned_library(user, name)
    if library.is_default:
        count = _empty_library(library)
        audit.log(user.id, audit.EMPTY_LIBRARY, f"{library.name}: {count} songs")
        audit.mark_library_dirty(library.id)
    else:
        count = _drop_library(library)
        audit.log(user.id, audit.DELETE_LIBRARY, f"{library.name}: {count} songs")
    return library, count


def members(user: User, name: str) -> tuple[Library, list[dict]]:
    library = visible_library(user, name)
    return library, libraries.members(library.id)


def kick(user: User, name: str, target: User | None) -> Library:
    library = _owned_library(user, name)
    if target is None:
        raise AppError("user not found")
    if libraries.member_role(library.id, target.id) != libraries.CONTRIBUTOR:
        raise AppError(f"{target.name} cannot push to {library.name}")
    libraries.add_member(library.id, target.id, SUBSCRIBER)
    audit.log(user.id, audit.KICK, f"{target.name} -> {library.name}")
    return library


def remove_member(user: User, name: str, target: User | None) -> Library:
    library = _owned_library(user, name)
    if target is None:
        raise AppError("user not found")
    role = libraries.member_role(library.id, target.id)
    if role == OWNER:
        raise AppError("cannot remove the owner")
    if role is None:
        raise AppError(f"{target.name} is not in {library.name}")
    libraries.remove_member(library.id, target.id)
    audit.log(user.id, audit.REMOVE_MEMBER, f"{target.name} -> {library.name}")
    return library


def writable_library(user: User, name: str | None = None) -> Library:
    library = visible_library(user, name) if name else libraries.default_for(user.id)
    if libraries.member_role(library.id, user.id) in WRITE_ROLES:
        return library
    if user.role == BASIC:
        raise AppError(NO_PERMISSION)
    owner = users.get(library.owner_id)
    if requests.pending(library.id, user.id):
        raise AppError(f"still waiting for {owner.name} to allow pushes to {library.name}")
    request = requests.create(library.id, user.id)
    audit.log(user.id, audit.REQUEST, library.name)
    raise ApprovalRequired(request, library, owner)


def decide_request(owner: User, request_id: int, allow: bool) -> tuple[PushRequest, Library, User]:
    request = requests.get(request_id)
    library = libraries.get(request.library_id) if request else None
    if library is None or library.owner_id != owner.id:
        raise AppError(NO_PERMISSION)
    if request.status != requests.PENDING:
        raise AppError(f"already {request.status}")
    requester = users.get(request.user_id)
    requests.decide(request, requests.ALLOWED if allow else requests.DENIED)
    if allow:
        libraries.add_member(library.id, requester.id, libraries.CONTRIBUTOR)
    audit.log(owner.id, audit.ALLOW if allow else audit.DENY, f"{requester.name} -> {library.name}")
    return request, library, requester


def parse_duration(text: str) -> int | None:
    if not DURATION_RE.match(text.strip()):
        return None
    units = dict(WINDOWS)
    seconds = sum(int(n or 1) * units[unit[0].lower()] for n, unit in UNIT_RE.findall(text))
    return seconds or None


def parse_limit(text: str) -> tuple[int, int] | None:
    words = [w for w in text.replace("/", " ").split() if w.lower() not in (RECURRING_FLAG, "per")]
    if len(words) < 2 or not words[0].isdigit() or int(words[0]) < 1:
        return None
    seconds = parse_duration("".join(words[1:]))
    return (int(words[0]), seconds) if seconds else None


def window_label(seconds: int) -> str:
    parts = []
    for unit, size in WINDOWS:
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count}{unit}")
    return "".join(parts) or "0m"


def max_size() -> int | None:
    value = settings.get(settings.MAX_SIZE)
    return int(value) if value else None


def set_max_size(admin: User, text: str | None) -> int | None:
    size = storage.parse_size(text) if text else None
    if text and not size:
        raise AppError("usage: /max 250M, or /max no")
    settings.put(settings.MAX_SIZE, str(size) if size else None)
    audit.log(admin.id, audit.MAX, storage.human_size(size) if size else "none")
    return size


def used_bytes(user_id: int) -> int:
    return jobs.used_bytes(user_id) + videos.used_bytes(user_id)


def _check_quota(used: int, quota: int | None, incoming: int, label: str = "quota") -> None:
    if quota is None:
        return
    if (used + incoming > quota) if incoming else (used >= quota):
        raise AppError(f"{label} exceeded {storage.human_size(used)} / {storage.human_size(quota)} used")


def require_quota(user: User, incoming: int = 0, media: str | None = None) -> None:
    _check_quota(used_bytes(user.id), user.quota_bytes, incoming)
    if media == "audio":
        _check_quota(jobs.used_bytes(user.id), user.audio_quota_bytes, incoming, "audio quota")
    elif media == "video":
        _check_quota(videos.used_bytes(user.id), user.video_quota_bytes, incoming, "video quota")


def _require_audio_size(user: User, size: int) -> None:
    if user.audio_max_bytes and size > user.audio_max_bytes:
        raise AppError(f"audio too large {storage.human_size(size)}, max {storage.human_size(user.audio_max_bytes)}")


def remove_video(video: videos.Video, status: str) -> None:
    storage.remove(Path(video.path), levels=1)
    videos.set_status(video, status)


def require_limit(user: User) -> None:
    if not user.limit_count:
        return
    since = db.ago(user.limit_seconds)
    used = jobs.downloads_since(user.id, since) + audit.count_since(user.id, audit.VIDEO, since)
    if used >= user.limit_count:
        raise AppError(f"limit reached {used} / {user.limit_count} per {window_label(user.limit_seconds)}")


def _require_review(job: Job) -> None:
    limit = max_size()
    if limit and job.track.size > limit:
        raise ReviewRequired(job)


def review(admin: User, job: Job | None, approve: bool) -> tuple[Job, User]:
    if not admin.admin:
        raise AppError(NO_PERMISSION)
    if job is None or job.status != jobs.REVIEW:
        raise AppError("already reviewed")
    owner = users.get(job.user_id)
    if not approve:
        jobs.set_status(job, jobs.FAILED, "rejected")
    audit.log(admin.id, audit.APPROVE if approve else audit.REJECT, describe(job))
    return job, owner


def remaining_quota(user: User, media: str | None = None) -> int | None:
    caps = []
    if user.quota_bytes is not None:
        caps.append(max(0, user.quota_bytes - used_bytes(user.id)))
    if media == "audio" and user.audio_quota_bytes is not None:
        caps.append(max(0, user.audio_quota_bytes - jobs.used_bytes(user.id)))
    if media == "video" and user.video_quota_bytes is not None:
        caps.append(max(0, user.video_quota_bytes - videos.used_bytes(user.id)))
    return min(caps) if caps else None


def save_song(user: User, job: Job, reviewed: bool = False) -> Path:
    library = libraries.get(job.library_id)
    if library is None or libraries.member_role(library.id, user.id) not in WRITE_ROLES:
        raise AppError(NO_PERMISSION)
    user = users.get(user.id)
    if user is None or not user.active:
        raise AppError(NO_PERMISSION)
    _require_audio_size(user, job.track.size)
    require_quota(user, job.track.size, media="audio")
    require_limit(user)
    if not reviewed:
        _require_review(job)
    caps = [c for c in (user.audio_max_bytes, remaining_quota(user, "audio")) if c is not None]
    cap = min(caps) if caps else None
    path = pipeline.save(job.track, library.name, max_filesize=cap) if cap is not None else pipeline.save(job.track, library.name)
    try:
        actual = path.stat().st_size
        _require_audio_size(user, actual)
        require_quota(user, actual, media="audio")
    except AppError:
        storage.remove(path)
        raise
    jobs.set_saved(job, [path])
    audit.log(user.id, audit.SAVE, describe(job))
    audit.mark_library_dirty(library.id)
    return path


def can_delete(user: User, job: Job) -> bool:
    library = libraries.get(job.library_id)
    return job.user_id == user.id or (library is not None and library.owner_id == user.id)


def delete_song(user: User, job: Job | None) -> None:
    if job is None or job.status != jobs.SAVED:
        raise AppError("song not found")
    if not can_delete(user, job):
        raise AppError(NO_PERMISSION)
    _remove_song(job)
    audit.log(user.id, audit.DELETE, describe(job))
    audit.mark_library_dirty(job.library_id)


def require_target(admin: User, target: User | None, allow_admin: bool = False) -> User:
    if target is None:
        raise AppError("user not found")
    if not allow_admin and (target.admin or target.id == admin.id):
        raise AppError("cannot remove the admin")
    return users.get(target.id)


def halt(admin: User, target: User | None, duration: str | None = None) -> User:
    target = require_target(admin, target)
    seconds = parse_duration(duration) if duration else None
    if duration and not seconds:
        raise AppError("usage: /u <id> halt, or /u <id> halt 15d")
    users.revoke(target, db.ahead(seconds) if seconds else None)
    audit.log(admin.id, audit.HALT, f"{target.name} {window_label(seconds) if seconds else 'indefinite'}")
    return target


def resume(admin: User, target: User | None) -> User:
    target = require_target(admin, target)
    if target.active:
        raise AppError(f"{target.name} is already active")
    target = users.reactivate(target, target.role)
    _grant(target)
    audit.log(admin.id, audit.RESUME, target.name)
    return target


def set_quota(admin: User, target: User | None, text: str | None) -> int | None:
    target = require_target(admin, target, allow_admin=True)
    quota = storage.parse_size(text) if text else None
    if text and not quota:
        raise AppError("usage: /u <id> quota 500M")
    users.set_quota(target, quota)
    audit.log(admin.id, audit.QUOTA, f"{target.name}: {storage.human_size(quota) if quota else 'none'}")
    return quota


def set_limit(admin: User, target: User | None, text: str | None) -> None:
    target = require_target(admin, target, allow_admin=True)
    limit = parse_limit(text) if text else None
    if text and not limit:
        raise AppError("usage: /u <id> limit 15 1d, or 5 1d12h, or 3 30m")
    users.set_limit(target, *(limit or (None, None)))
    audit.log(admin.id, audit.LIMIT, f"{target.name}: {text or 'none'}")


def set_audio(admin: User, target: User | None, negate: bool, params: list[str]) -> None:
    target = require_target(admin, target, allow_admin=True)
    words = [word.lower() for word in params]
    if negate and words:
        raise AppError("usage: /u <id> a 50M, a no limit, a quota 500M, a no quota")
    if negate:
        users.set_fields(target, audio_max_bytes=None)
        detail = "no limit"
    elif words in (["no"], ["no", "limit"], ["limit", "no"]):
        users.set_fields(target, audio_max_bytes=None)
        detail = "no limit"
    elif words in (["no", "quota"], ["quota", "no"]):
        users.set_fields(target, audio_quota_bytes=None)
        detail = "no quota"
    elif words[:1] == ["quota"] and len(words) > 1:
        size = storage.parse_size("".join(words[1:]))
        if not size:
            raise AppError("usage: /u <id> a quota 500M, or a no quota")
        users.set_fields(target, audio_quota_bytes=size)
        detail = f"quota {storage.human_size(size)}"
    elif words[:1] == ["limit"] and len(words) > 1:
        size = storage.parse_size("".join(words[1:]))
        if not size:
            raise AppError("usage: /u <id> a 50M, or a no limit")
        users.set_fields(target, audio_max_bytes=size)
        detail = f"limit {storage.human_size(size)}"
    elif words and storage.parse_size("".join(words)):
        size = storage.parse_size("".join(words))
        users.set_fields(target, audio_max_bytes=size)
        detail = f"limit {storage.human_size(size)}"
    else:
        raise AppError("usage: /u <id> a 50M, a no limit, a quota 500M, a no quota")
    audit.log(admin.id, audit.AUDIO_ACCESS, f"{target.name}: {detail}")


def set_role(admin: User, target: User | None, word: str) -> str:
    target = require_target(admin, target)
    role = ROLES[word]
    users.set_role(target, role)
    if role == BASIC:
        libraries.demote_contributor(target.id)
    audit.log(admin.id, audit.ROLE, f"{target.name}: {role}")
    return role


def purge(admin: User, target: User | None) -> int:
    target = require_target(admin, target)
    users.purge(target)
    count = sum(_drop_library(library) for library in libraries.owned_by(target.id))
    songs = jobs.saved_by_user(target.id)
    for job in songs:
        _remove_song(job)
        audit.mark_library_dirty(job.library_id)
    libraries.remove_memberships(target.id)
    for video in videos.stored_for(target.id):
        remove_video(video, videos.DELETED)
    count += len(songs)
    audit.log(admin.id, audit.PURGE, f"{target.name}: {count} songs")
    return count
