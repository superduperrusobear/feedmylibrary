import logging
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import requests

import config
from core import layout, storage
from core import videos as core_videos
from core.errors import NO_PERMISSION, AppError
from database import audit, libraries, users
from database.users import User

MUSIC = "music"
HOME_VIDEOS = "homevideos"
VIDEO_SUFFIX = " videos"
PASSWORD_BYTES = 12
TIMEOUT = 30
ERROR_TEXT = 200
CLIENT = 'MediaBrowser Client="feedmylibrary", Device="bot", DeviceId="feedmylibrary-bot", Version="1.0"'

log = logging.getLogger(__name__)
_lock = threading.Lock()


@dataclass
class SyncResult:
    created: list[tuple[User, str]] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    libraries_added: int = 0
    libraries_removed: int = 0
    users_deleted: int = 0
    policies_updated: int = 0


@dataclass
class Target:
    key: tuple[str, int]
    name: str
    collection: str
    path: str
    recorded: str | None
    record: Callable[[str | None], None]


def enabled() -> bool:
    return bool(config.JELLYFIN_URL and config.JELLYFIN_API_KEY)


def _call(method: str, path: str, **kwargs):
    headers = {"Authorization": f'{CLIENT}, Token="{config.JELLYFIN_API_KEY}"'}
    response = requests.request(method, f"{config.JELLYFIN_URL}{path}", headers=headers, timeout=TIMEOUT, **kwargs)
    if not response.ok:
        raise AppError(f"jellyfin {method} {path} -> {response.status_code} {response.text.strip()[:ERROR_TEXT]}")
    return response.json() if response.content and "json" in response.headers.get("Content-Type", "") else None


def password() -> str:
    return secrets.token_urlsafe(PASSWORD_BYTES)


def _music_folder(name: str) -> str:
    return str(PurePosixPath(config.JELLYFIN_MUSIC_PATH) / storage.safe(name, "library"))


def _video_folder(user: User) -> str:
    return str(PurePosixPath(config.JELLYFIN_VIDEO_PATH) / storage.safe(user.name, "user"))


def _video_users(everyone: list[User]) -> list[User]:
    return [u for u in everyone if not u.purged_at and core_videos.allowed(u)]


def _library_target(library) -> Target:
    return Target(
        key=("library", library.id),
        name=library.name,
        collection=MUSIC,
        path=_music_folder(library.name),
        recorded=library.jellyfin_id,
        record=lambda item_id: libraries.set_jellyfin_id(library, item_id),
    )


def _video_target(user: User) -> Target:
    return Target(
        key=("video", user.id),
        name=user.name + VIDEO_SUFFIX,
        collection=HOME_VIDEOS,
        path=_video_folder(user),
        recorded=user.jellyfin_video_id,
        record=lambda item_id: users.set_jellyfin_video_id(user, item_id),
    )


def _targets(everyone: list[User]) -> list[Target]:
    return [_library_target(library) for library in libraries.live()] + [_video_target(u) for u in _video_users(everyone)]


def _folders() -> list[dict]:
    return _call("GET", "/Library/VirtualFolders") or []


def _add_folder(target: Target) -> str:
    options = {"LibraryOptions": {"EnableRealtimeMonitor": True, "PathInfos": [{"Path": target.path}]}}
    params = {"name": target.name, "collectionType": target.collection, "paths": [target.path], "refreshLibrary": "true"}
    _call("POST", "/Library/VirtualFolders", params=params, json=options)
    created = next((folder for folder in _folders() if folder["Name"] == target.name), None)
    if created is None:
        raise AppError(f"jellyfin did not create library {target.name}")
    target.record(created["ItemId"])
    return created["ItemId"]


def _remove_recorded(item_id: str, by_id: dict[str, dict], result: SyncResult) -> None:
    folder = by_id.get(item_id)
    if folder is not None:
        _call("DELETE", "/Library/VirtualFolders", params={"name": folder["Name"], "refreshLibrary": "false"})
        result.libraries_removed += 1


def _sync_folders(everyone: list[User], result: SyncResult) -> dict[tuple[str, int], str]:
    by_id = {folder["ItemId"]: folder for folder in _folders()}
    for library in libraries.deleted_with_jellyfin():
        _remove_recorded(library.jellyfin_id, by_id, result)
        libraries.set_jellyfin_id(library, None)
    wanted_video = {user.id for user in _video_users(everyone)}
    for user in everyone:
        if user.jellyfin_video_id and user.id not in wanted_video:
            _remove_recorded(user.jellyfin_video_id, by_id, result)
            users.set_jellyfin_video_id(user, None)
    remote = _folders() if result.libraries_removed else list(by_id.values())
    by_id = {folder["ItemId"]: folder for folder in remote}
    by_name = {folder["Name"].lower(): folder for folder in remote}
    ids = {}
    for target in _targets(everyone):
        if target.recorded and target.recorded in by_id:
            ids[target.key] = target.recorded
        elif target.name.lower() in by_name:
            result.conflicts.append(f"library {target.name} already exists in jellyfin and was not made by the bot")
        else:
            try:
                ids[target.key] = _add_folder(target)
                result.libraries_added += 1
            except Exception as e:
                log.warning("could not create jellyfin library %s: %s", target.name, e)
                result.conflicts.append(f"library {target.name} could not be created: {e}")
    return ids


def _allowed_folders(user: User, ids: dict[tuple[str, int], str]) -> list[str]:
    keys = [("library", library_id) for library_id in libraries.member_ids(user.id)]
    if core_videos.allowed(user):
        keys.append(("video", user.id))
    return sorted(ids[key] for key in keys if key in ids)


def _sync_policy(remote: dict, user: User, ids: dict[tuple[str, int], str]) -> bool:
    policy = dict(remote["Policy"])
    wanted = {
        "IsAdministrator": False,
        "IsDisabled": not user.active,
        "EnableAllFolders": False,
        "EnabledFolders": _allowed_folders(user, ids),
        "EnableContentDeletion": False,
    }
    if all(policy.get(key) == value for key, value in wanted.items()):
        return False
    _call("POST", f"/Users/{remote['Id']}/Policy", json={**policy, **wanted})
    return True


def _provision(user: User, ids: dict[tuple[str, int], str]) -> tuple[dict, str]:
    secret = password()
    account = _call("POST", "/Users/New", json={"Name": user.name, "Password": secret})
    try:
        _sync_policy(account, user, ids)
    except Exception:
        _call("DELETE", f"/Users/{account['Id']}")
        raise
    users.set_jellyfin_id(user, account["Id"])
    return account, secret


def _sync_users(everyone: list[User], ids: dict[tuple[str, int], str], result: SyncResult) -> None:
    remote = _call("GET", "/Users") or []
    by_id = {account["Id"]: account for account in remote}
    by_name = {account["Name"].lower(): account for account in remote}
    for user in everyone:
        if user.admin:
            continue
        account = by_id.get(user.jellyfin_id) if user.jellyfin_id else None
        if user.purged_at:
            if account and not account["Policy"].get("IsAdministrator"):
                _call("DELETE", f"/Users/{account['Id']}")
                result.users_deleted += 1
            if user.jellyfin_id:
                users.set_jellyfin_id(user, None)
            continue
        if account is None:
            if user.name.lower() in by_name:
                result.conflicts.append(f"account {user.name} already exists in jellyfin and is not linked to bot user {user.id}")
                continue
            account, secret = _provision(user, ids)
            result.created.append((user, secret))
        elif account["Policy"].get("IsAdministrator"):
            result.conflicts.append(f"bot user {user.id} is linked to jellyfin admin {account['Name']}, left untouched")
        elif _sync_policy(account, user, ids):
            result.policies_updated += 1


def sync() -> SyncResult:
    result = SyncResult()
    if not enabled():
        return result
    with _lock:
        everyone = users.everyone()
        layout.repair()
        ids = _sync_folders(everyone, result)
        _sync_users(everyone, ids, result)
    return result


def _accounts() -> list[dict]:
    return _call("GET", "/Users") or []


def accounts() -> list[dict]:
    if not enabled():
        raise AppError("jellyfin is not configured")
    rows = []
    for account in _accounts():
        linked = users.by_jellyfin_id(account["Id"])
        rows.append({
            "id": account["Id"],
            "name": account["Name"],
            "admin": bool(account["Policy"].get("IsAdministrator")),
            "linked": f"#{linked.id} {linked.name}" if linked else "",
        })
    return rows


def link(admin: User, target: User | None, jellyfin_id: str) -> dict:
    if not admin.admin:
        raise AppError(NO_PERMISSION)
    if not enabled():
        raise AppError("jellyfin is not configured")
    if target is None or target.purged_at:
        raise AppError("user not found")
    if target.admin:
        raise AppError("the admin manages their own jellyfin login")
    account = next((a for a in _accounts() if a["Id"] == jellyfin_id), None)
    if account is None:
        raise AppError(f"no jellyfin account with id {jellyfin_id}")
    if account["Policy"].get("IsAdministrator"):
        raise AppError("cannot link a jellyfin administrator")
    owner = users.by_jellyfin_id(jellyfin_id)
    if owner is not None and owner.id != target.id:
        raise AppError(f"already linked to bot user {owner.id}")
    users.set_jellyfin_id(target, jellyfin_id)
    audit.log(admin.id, audit.JELLYFIN_LINK, f"{target.name} -> {account['Name']}")
    return account


def unlink(admin: User, target: User | None) -> None:
    if not admin.admin:
        raise AppError(NO_PERMISSION)
    if target is None or not target.jellyfin_id:
        raise AppError("user is not linked")
    users.set_jellyfin_id(target, None)
    audit.log(admin.id, audit.JELLYFIN_UNLINK, target.name)


def reset_password(user: User) -> str:
    if not enabled():
        raise AppError("jellyfin is not configured")
    account = next((a for a in _accounts() if a["Id"] == user.jellyfin_id), None) if user.jellyfin_id else None
    if account is None or account["Policy"].get("IsAdministrator"):
        raise AppError("no jellyfin account to reset")
    secret = password()
    _call("POST", "/Users/Password", params={"userId": account["Id"]}, json={"CurrentPw": "", "NewPw": secret})
    return secret
