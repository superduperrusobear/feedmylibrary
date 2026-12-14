import logging
import secrets
import threading
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import requests

import config
from core import storage
from core import videos as core_videos
from core.errors import AppError
from database import libraries, users
from database.users import User

MUSIC = "music"
HOME_VIDEOS = "homevideos"
VIDEO_SUFFIX = " videos"
PASSWORD_BYTES = 12
TIMEOUT = 30
CLIENT = 'MediaBrowser Client="feedmylibrary", Device="bot", DeviceId="feedmylibrary-bot", Version="1.0"'

log = logging.getLogger(__name__)
_lock = threading.Lock()


@dataclass
class SyncResult:
    created: list[tuple[User, str]] = field(default_factory=list)
    libraries_added: int = 0
    libraries_removed: int = 0
    users_deleted: int = 0
    policies_updated: int = 0


def enabled() -> bool:
    return bool(config.JELLYFIN_URL and config.JELLYFIN_API_KEY)


def _call(method: str, path: str, **kwargs):
    headers = {"Authorization": f'{CLIENT}, Token="{config.JELLYFIN_API_KEY}"'}
    response = requests.request(method, f"{config.JELLYFIN_URL}{path}", headers=headers, timeout=TIMEOUT, **kwargs)
    response.raise_for_status()
    return response.json() if response.content and "json" in response.headers.get("Content-Type", "") else None


def password() -> str:
    return secrets.token_urlsafe(PASSWORD_BYTES)


def _music_folder(name: str) -> str:
    return str(PurePosixPath(config.JELLYFIN_MUSIC_PATH) / storage.safe(name, "library"))


def _video_folder(user: User) -> str:
    return str(PurePosixPath(config.JELLYFIN_VIDEO_PATH) / storage.safe(user.name, "user"))


def _managed(folder: dict) -> bool:
    roots = (config.JELLYFIN_MUSIC_PATH + "/", config.JELLYFIN_VIDEO_PATH + "/")
    return any(location.startswith(roots) for location in folder.get("Locations") or [])


def _video_users(everyone: list[User]) -> list[User]:
    return [u for u in everyone if not u.purged_at and core_videos.allowed(u)]


def _desired_folders(everyone: list[User]) -> dict[str, tuple[str, str]]:
    desired = {library.name: (MUSIC, _music_folder(library.name)) for library in libraries.live()}
    for user in _video_users(everyone):
        desired[user.name + VIDEO_SUFFIX] = (HOME_VIDEOS, _video_folder(user))
    return desired


def _ensure_local_dirs(everyone: list[User]) -> None:
    for library in libraries.live():
        storage.library_root(config.LIBRARY_ROOT, library.name).mkdir(parents=True, exist_ok=True)
    for user in _video_users(everyone):
        (config.VIDEO_ROOT / storage.safe(user.name, "user")).mkdir(parents=True, exist_ok=True)


def _add_folder(name: str, collection: str, path: str) -> None:
    options = {"LibraryOptions": {"EnableRealtimeMonitor": True, "PathInfos": [{"Path": path}]}}
    params = {"name": name, "collectionType": collection, "paths": [path], "refreshLibrary": "true"}
    _call("POST", "/Library/VirtualFolders", params=params, json=options)


def _sync_folders(everyone: list[User], result: SyncResult) -> dict[str, str]:
    desired = _desired_folders(everyone)
    existing = {folder["Name"]: folder for folder in _call("GET", "/Library/VirtualFolders") or []}
    for name, folder in existing.items():
        if _managed(folder) and name not in desired:
            _call("DELETE", "/Library/VirtualFolders", params={"name": name, "refreshLibrary": "false"})
            result.libraries_removed += 1
    for name, (collection, path) in desired.items():
        if name not in existing:
            _add_folder(name, collection, path)
            result.libraries_added += 1
    folders = _call("GET", "/Library/VirtualFolders") or []
    return {folder["Name"]: folder["ItemId"] for folder in folders if folder["Name"] in desired}


def _allowed_folders(user: User, ids: dict[str, str]) -> list[str]:
    member = set(libraries.member_ids(user.id))
    names = [library.name for library in libraries.live() if library.id in member]
    if core_videos.allowed(user):
        names.append(user.name + VIDEO_SUFFIX)
    return sorted(ids[name] for name in names if name in ids)


def _sync_policy(remote: dict, user: User, ids: dict[str, str]) -> bool:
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


def _find(user: User, by_id: dict[str, dict], by_name: dict[str, dict]) -> dict | None:
    if user.jellyfin_id and user.jellyfin_id in by_id:
        return by_id[user.jellyfin_id]
    return by_name.get(user.name.lower())


def _provision(user: User, ids: dict[str, str]) -> tuple[dict, str]:
    secret = password()
    account = _call("POST", "/Users/New", json={"Name": user.name, "Password": secret})
    try:
        _sync_policy(account, user, ids)
    except Exception:
        _call("DELETE", f"/Users/{account['Id']}")
        raise
    return account, secret


def _sync_users(everyone: list[User], ids: dict[str, str], result: SyncResult) -> None:
    remote = _call("GET", "/Users") or []
    by_id = {account["Id"]: account for account in remote}
    by_name = {account["Name"].lower(): account for account in remote}
    for user in everyone:
        if user.admin:
            continue
        account = _find(user, by_id, by_name)
        if account and account["Policy"].get("IsAdministrator"):
            continue
        if user.purged_at:
            if account:
                _call("DELETE", f"/Users/{account['Id']}")
                result.users_deleted += 1
            if user.jellyfin_id:
                users.set_jellyfin_id(user, None)
            continue
        if account is None:
            account, secret = _provision(user, ids)
            result.created.append((user, secret))
        elif _sync_policy(account, user, ids):
            result.policies_updated += 1
        if user.jellyfin_id != account["Id"]:
            users.set_jellyfin_id(user, account["Id"])


def sync() -> SyncResult:
    result = SyncResult()
    if not enabled():
        return result
    with _lock:
        everyone = users.everyone()
        _ensure_local_dirs(everyone)
        ids = _sync_folders(everyone, result)
        _sync_users(everyone, ids, result)
    return result


def reset_password(user: User) -> str:
    if not enabled():
        raise AppError("jellyfin is not configured")
    remote = _call("GET", "/Users") or []
    account = _find(user, {a["Id"]: a for a in remote}, {a["Name"].lower(): a for a in remote})
    if account is None or account["Policy"].get("IsAdministrator"):
        raise AppError("no jellyfin account to reset")
    secret = password()
    _call("POST", "/Users/Password", params={"userId": account["Id"]}, json={"CurrentPw": "", "NewPw": secret})
    return secret
