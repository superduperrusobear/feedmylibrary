import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import requests

import config
from core import layout, storage
from core import videos as core_videos
from core.errors import AppError
from database import audit, libraries, users
from database.users import User

MUSIC = "music"
HOME_VIDEOS = "homevideos"
VIDEO_SUFFIX = " videos"
PASSWORD_BYTES = 12
MIN_PASSWORD_LEN = 4
FOLDER_WAIT_ATTEMPTS = 5
FOLDER_WAIT_SECONDS = 0.5
TIMEOUT = 30
ERROR_TEXT = 200
CLIENT = 'MediaBrowser Client="feedmylibrary", Device="bot", DeviceId="feedmylibrary-bot", Version="1.0"'
REFRESH_PARAMS = {
    "Recursive": "true",
    "MetadataRefreshMode": "Default",
    "ImageRefreshMode": "Default",
    "ReplaceAllMetadata": "false",
    "ReplaceAllImages": "false",
}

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
    return config.jellyfin_enabled()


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
    return [_library_target(library) for library in libraries.live()] + [
        _video_target(u) for u in core_videos.video_users(everyone)
    ]


def _folders() -> list[dict]:
    return _call("GET", "/Library/VirtualFolders") or []


def _accounts() -> list[dict]:
    return _call("GET", "/Users") or []


def _add_folder(target: Target) -> str:
    options = {"LibraryOptions": {"EnableRealtimeMonitor": True, "PathInfos": [{"Path": target.path}]}}
    params = {"name": target.name, "collectionType": target.collection, "paths": [target.path], "refreshLibrary": "true"}
    _call("POST", "/Library/VirtualFolders", params=params, json=options)
    for attempt in range(FOLDER_WAIT_ATTEMPTS):
        created = next((folder for folder in _folders() if folder["Name"] == target.name and folder.get("ItemId")), None)
        if created is not None:
            target.record(created["ItemId"])
            return created["ItemId"]
        if attempt + 1 < FOLDER_WAIT_ATTEMPTS:
            time.sleep(FOLDER_WAIT_SECONDS)
    raise AppError(f"jellyfin did not create library {target.name}")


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
    wanted_video = {user.id for user in core_videos.video_users(everyone)}
    for user in everyone:
        if user.jellyfin_video_id and user.id not in wanted_video:
            _remove_recorded(user.jellyfin_video_id, by_id, result)
            users.set_jellyfin_video_id(user, None)
    remote = _folders() if result.libraries_removed else list(by_id.values())
    by_id = {folder["ItemId"]: folder for folder in remote}
    by_name = {folder["Name"].lower(): folder for folder in remote}
    by_path = {loc.rstrip("/"): folder for folder in remote for loc in (folder.get("Locations") or [])}
    ids = {}
    for target in _targets(everyone):
        if target.recorded and target.recorded in by_id:
            ids[target.key] = target.recorded
        elif target.path.rstrip("/") in by_path:
            folder = by_path[target.path.rstrip("/")]
            target.record(folder["ItemId"])
            ids[target.key] = folder["ItemId"]
        elif target.name.lower() in by_name:
            other = by_name[target.name.lower()]
            result.conflicts.append(f"library {target.name} already exists in jellyfin at {other.get('Locations') or []}")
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
        "EnableUserPreferenceAccess": True,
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
    remote = _accounts()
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
            existing = by_name.get(user.name.lower())
            if existing is not None:
                if existing["Policy"].get("IsAdministrator"):
                    result.conflicts.append(f"account {user.name} is a jellyfin admin, left untouched")
                    continue
                owner = users.by_jellyfin_id(existing["Id"])
                if owner is not None and owner.id != user.id:
                    result.conflicts.append(f"account {user.name} is already linked to bot user {owner.id}")
                    continue
                users.set_jellyfin_id(user, existing["Id"])
                if _sync_policy(existing, user, ids):
                    result.policies_updated += 1
                continue
            account, secret = _provision(user, ids)
            result.created.append((user, secret))
        elif account["Policy"].get("IsAdministrator"):
            result.conflicts.append(f"bot user {user.id} is linked to jellyfin admin {account['Name']}, left untouched")
        elif _sync_policy(account, user, ids):
            result.policies_updated += 1


def sync(refresh: bool = False) -> SyncResult:
    result = SyncResult()
    if not enabled():
        return result
    with _lock:
        everyone = users.everyone()
        layout.repair()
        ids = _sync_folders(everyone, result)
        _sync_users(everyone, ids, result)
        if refresh:
            _call("POST", "/Library/Refresh")
    return result


def needs_sync(library_ids: set[int], video_user_ids: set[int]) -> bool:
    for library_id in library_ids:
        library = libraries.get(library_id)
        if library is not None and library.jellyfin_id is None:
            return True
    for user_id in video_user_ids:
        user = users.get(user_id)
        if user is not None and not user.purged_at and core_videos.allowed(user) and user.jellyfin_video_id is None:
            return True
    return False


def _requeue(library_ids: set[int], video_user_ids: set[int]) -> None:
    for library_id in library_ids:
        audit.mark_library_dirty(library_id)
    for user_id in video_user_ids:
        audit.mark_video_dirty(user_id)


def refresh(library_ids: set[int], video_user_ids: set[int]) -> int:
    if not enabled():
        return 0
    item_ids: set[str] = set()
    for library_id in library_ids:
        library = libraries.get(library_id)
        if library and library.jellyfin_id:
            item_ids.add(library.jellyfin_id)
    for user_id in video_user_ids:
        user = users.get(user_id)
        if user and user.jellyfin_video_id:
            item_ids.add(user.jellyfin_video_id)
    count = 0
    fallback_needed = False
    for item_id in item_ids:
        try:
            _call("POST", f"/Items/{item_id}/Refresh", params=REFRESH_PARAMS)
            count += 1
        except AppError as e:
            log.warning("jellyfin item refresh failed for %s, falling back to full refresh: %s", item_id, e)
            fallback_needed = True
        except Exception as e:
            log.warning("jellyfin refresh failed for %s: %s", item_id, e)
            _requeue(library_ids, video_user_ids)
            return count
    if fallback_needed:
        try:
            _call("POST", "/Library/Refresh")
            count += 1
        except Exception as e:
            log.warning("jellyfin full refresh fallback failed: %s", e)
            _requeue(library_ids, video_user_ids)
    return count


def set_password(user: User, new_password: str) -> None:
    if not enabled():
        raise AppError("jellyfin is not configured")
    if user.admin:
        raise AppError("the admin manages their own jellyfin login")
    if user.purged_at:
        raise AppError("user is purged")
    if len(new_password) < MIN_PASSWORD_LEN:
        raise AppError(f"password must be at least {MIN_PASSWORD_LEN} characters")
    if not user.jellyfin_id:
        sync()
        user = users.get(user.id)
    account = next((a for a in _accounts() if a["Id"] == user.jellyfin_id), None) if user and user.jellyfin_id else None
    if account is None or account["Policy"].get("IsAdministrator"):
        raise AppError("no jellyfin account to update")
    params = {"userId": account["Id"]}
    try:
        _call("POST", "/Users/Password", params=params, json={"CurrentPw": "", "NewPw": new_password})
    except AppError:
        _call("POST", "/Users/Password", params=params, json={"ResetPassword": True})
        _call("POST", "/Users/Password", params=params, json={"CurrentPw": "", "NewPw": new_password})


def reset_password(user: User) -> str:
    secret = password()
    set_password(user, secret)
    return secret
