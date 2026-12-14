import asyncio
import itertools

import pytest

import config
from bot import jellyfin as bot_jellyfin
from core import accounts, jellyfin, pipeline, storage, videos
from core.errors import AppError
from core.models import Track
from database import audit, jobs, libraries, users
from database.users import BASIC, PRIVILEGED

PROVIDERS = {"AuthenticationProviderId": "default-auth", "PasswordResetProviderId": "default-reset"}


class FakeJellyfin:
    def __init__(self):
        self.ids = itertools.count(1)
        self.users = {}
        self.folders = {}
        self.passwords = {}
        self.refreshed = []
        self.full_refreshes = 0

    def add_user(self, name, admin=False):
        user_id = f"u{next(self.ids)}"
        self.users[user_id] = {
            "Id": user_id,
            "Name": name,
            "Policy": {**PROVIDERS, "IsAdministrator": admin, "EnableAllFolders": True, "EnabledFolders": [], "IsDisabled": False},
        }
        return self.users[user_id]

    def add_folder(self, name, collection, path):
        self.folders[name] = {"Name": name, "ItemId": f"f{next(self.ids)}", "CollectionType": collection, "Locations": [path]}
        return self.folders[name]

    def __call__(self, method, path, params=None, json=None):
        if (method, path) == ("GET", "/Users"):
            return list(self.users.values())
        if (method, path) == ("POST", "/Users/New"):
            user = self.add_user(json["Name"])
            self.passwords[user["Id"]] = json["Password"]
            return user
        if method == "DELETE" and path.startswith("/Users/"):
            del self.users[path.rsplit("/", 1)[1]]
            return None
        if method == "POST" and path.endswith("/Policy"):
            assert set(PROVIDERS) <= set(json)
            self.users[path.split("/")[2]]["Policy"] = json
            return None
        if (method, path) == ("POST", "/Users/Password"):
            self.passwords[params["userId"]] = json["NewPw"]
            return None
        if (method, path) == ("GET", "/Library/VirtualFolders"):
            return list(self.folders.values())
        if (method, path) == ("POST", "/Library/VirtualFolders"):
            self.add_folder(params["name"], params["collectionType"], json["LibraryOptions"]["PathInfos"][0]["Path"])
            return None
        if (method, path) == ("DELETE", "/Library/VirtualFolders"):
            del self.folders[params["name"]]
            return None
        if method == "POST" and path.startswith("/Items/") and path.endswith("/Refresh"):
            self.refreshed.append(path.split("/")[2])
            return None
        if (method, path) == ("POST", "/Library/Refresh"):
            self.full_refreshes += 1
            return None
        raise AssertionError(f"unexpected {method} {path}")

    def policy(self, name):
        return next(u["Policy"] for u in self.users.values() if u["Name"] == name)

    def folder_id(self, name):
        return self.folders[name]["ItemId"]


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, **kwargs):
        self.sent.append((chat_id, kwargs))


@pytest.fixture
def fake(env, monkeypatch):
    server = FakeJellyfin()
    monkeypatch.setattr(config, "JELLYFIN_URL", "http://jellyfin:8096")
    monkeypatch.setattr(config, "JELLYFIN_API_KEY", "key")
    monkeypatch.setattr(config, "JELLYFIN_MUSIC_PATH", "/media/music")
    monkeypatch.setattr(config, "JELLYFIN_VIDEO_PATH", "/media/videos")
    monkeypatch.setattr(jellyfin, "_call", lambda method, path, **kw: server(method, path, kw.get("params"), kw.get("json")))
    return server


def _member(admin, telegram_id, name, role):
    token, _ = accounts.create_invite(admin, role, 7)
    return accounts.join(token, telegram_id, name)


def test_disabled_without_config(env):
    assert not jellyfin.enabled()
    assert jellyfin.sync().created == []


def test_creates_accounts_and_libraries(admin, fake):
    _member(admin, 2, "pal", PRIVILEGED)
    result = jellyfin.sync()
    assert [(user.name, len(secret)) for user, secret in result.created] == [("pal", 16)]
    assert fake.folders["pal"]["Locations"] == ["/media/music/pal"]
    assert fake.folders["boss"]["CollectionType"] == "music"
    assert "boss videos" in fake.folders
    policy = fake.policy("pal")
    assert policy["EnableAllFolders"] is False and policy["IsAdministrator"] is False
    assert policy["EnabledFolders"] == [fake.folder_id("pal")]
    assert (config.LIBRARY_ROOT / "pal").is_dir()
    assert jellyfin.sync().created == []


def test_access_follows_memberships(admin, fake):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    accounts.create_library(admin, "mix", "public")
    accounts.subscribe(pal, "mix")
    jellyfin.sync()
    assert fake.policy("pal")["EnabledFolders"] == sorted([fake.folder_id("pal"), fake.folder_id("mix")])
    accounts.unsubscribe(pal, "mix")
    jellyfin.sync()
    assert fake.policy("pal")["EnabledFolders"] == [fake.folder_id("pal")]


def test_video_library_only_with_access(admin, fake):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    jellyfin.sync()
    assert "pal videos" not in fake.folders
    videos.set_access(admin, pal, False, [])
    jellyfin.sync()
    assert fake.folders["pal videos"]["CollectionType"] == "homevideos"
    assert fake.folder_id("pal videos") in fake.policy("pal")["EnabledFolders"]
    videos.set_access(admin, pal, True, [])
    jellyfin.sync()
    assert "pal videos" not in fake.folders


def test_halt_disables_and_purge_deletes(admin, fake):
    pal = _member(admin, 2, "pal", BASIC)
    jellyfin.sync()
    accounts.halt(admin, pal)
    jellyfin.sync()
    assert fake.policy("pal")["IsDisabled"] is True
    accounts.resume(admin, pal)
    jellyfin.sync()
    assert fake.policy("pal")["IsDisabled"] is False
    accounts.purge(admin, pal)
    result = jellyfin.sync()
    assert result.users_deleted == 1 and "pal" not in fake.folders
    assert all(u["Name"] != "pal" for u in fake.users.values())


def test_deleted_library_is_removed(admin, fake):
    accounts.create_library(admin, "mix", "private")
    jellyfin.sync()
    accounts.delete_library(admin, "mix")
    assert jellyfin.sync().libraries_removed == 1 and "mix" not in fake.folders


def test_leaves_unmanaged_things_alone(admin, fake):
    fake.add_folder("Movies", "movies", "/media/movies")
    owner = fake.add_user("pal", admin=True)
    _member(admin, 2, "pal", BASIC)
    result = jellyfin.sync()
    assert "Movies" in fake.folders
    assert owner["Policy"]["IsAdministrator"] is True and owner["Policy"]["EnableAllFolders"] is True
    assert any("jellyfin admin" in c for c in result.conflicts)
    assert all(u["Name"] != "boss" for u in fake.users.values())


def test_unrecorded_library_under_music_path_survives(admin, fake):
    fake.add_folder("Hand Made", "music", "/media/music/handmade")
    fake.add_folder("All Music", "music", "/media/music")
    for _ in range(2):
        result = jellyfin.sync()
        assert "Hand Made" in fake.folders and "All Music" in fake.folders
        assert result.libraries_removed == 0


def test_auto_adopts_library_at_bot_path(admin, fake):
    existing = fake.add_folder("pal", "music", "/media/music/pal")
    pal = _member(admin, 2, "pal", BASIC)
    result = jellyfin.sync()
    assert result.conflicts == []
    assert libraries.by_name("pal").jellyfin_id == existing["ItemId"]
    assert fake.policy("pal")["EnabledFolders"] == [existing["ItemId"]]


def test_same_name_library_at_other_path_is_not_adopted_or_removed(admin, fake):
    fake.add_folder("mix", "music", "/media/music/someone-elses")
    original = fake.folder_id("mix")
    accounts.create_library(admin, "mix", "public")
    result = jellyfin.sync()
    assert any("library mix already exists" in conflict for conflict in result.conflicts)
    assert libraries.by_name("mix").jellyfin_id is None
    accounts.delete_library(admin, "mix")
    jellyfin.sync()
    assert fake.folder_id("mix") == original


def test_bot_library_removed_by_recorded_id_even_if_renamed(admin, fake):
    accounts.create_library(admin, "mix", "public")
    jellyfin.sync()
    recorded = libraries.by_name("mix").jellyfin_id
    assert recorded == fake.folder_id("mix")
    fake.folders["Renamed In Jellyfin"] = fake.folders.pop("mix")
    fake.folders["Renamed In Jellyfin"]["Name"] = "Renamed In Jellyfin"
    assert jellyfin.sync().libraries_added == 0
    accounts.delete_library(admin, "mix")
    assert jellyfin.sync().libraries_removed == 1
    assert "Renamed In Jellyfin" not in fake.folders


def test_recreated_library_name_after_delete(admin, fake):
    accounts.create_library(admin, "mix", "public")
    jellyfin.sync()
    first = fake.folder_id("mix")
    accounts.delete_library(admin, "mix")
    accounts.create_library(admin, "mix", "private")
    result = jellyfin.sync()
    assert result.conflicts == [] and fake.folder_id("mix") != first
    assert libraries.by_name("mix").jellyfin_id == fake.folder_id("mix")


def test_video_library_removed_by_recorded_id(admin, fake):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    videos.set_access(admin, pal, False, [])
    jellyfin.sync()
    recorded = users.get(pal.id).jellyfin_video_id
    assert recorded == fake.folder_id("pal videos")
    fake.add_folder("pal clips", "homevideos", "/media/videos/pal-old")
    videos.set_access(admin, pal, True, [])
    jellyfin.sync()
    assert "pal videos" not in fake.folders and "pal clips" in fake.folders
    assert users.get(pal.id).jellyfin_video_id is None


def test_reset_and_set_password(admin, fake):
    pal = _member(admin, 2, "pal", BASIC)
    jellyfin.set_password(pal, "my-secret-pass")
    account = next(u for u in fake.users.values() if u["Name"] == "pal")
    assert fake.passwords[account["Id"]] == "my-secret-pass"
    assert account["Policy"]["EnableUserPreferenceAccess"] is True
    secret = jellyfin.reset_password(users.get(pal.id))
    assert fake.passwords[account["Id"]] == secret
    with pytest.raises(AppError, match="at least 4 characters"):
        jellyfin.set_password(users.get(pal.id), "123")
    with pytest.raises(AppError, match="admin manages"):
        jellyfin.reset_password(admin)


def test_default_library_stays_on_empty(admin, fake):
    accounts.delete_library(admin, "boss")
    jellyfin.sync()
    assert "boss" in fake.folders
    assert libraries.default_for(admin.id) is not None


def test_auto_adopts_non_admin_same_name_account(admin, fake):
    existing = fake.add_user("pal")
    pal = _member(admin, 2, "pal", BASIC)
    result = jellyfin.sync()
    assert result.conflicts == [] and result.created == []
    assert users.get(pal.id).jellyfin_id == existing["Id"]
    assert existing["Policy"]["EnableAllFolders"] is False
    assert existing["Policy"]["EnabledFolders"] == [fake.folder_id("pal")]


def test_follows_stored_id_after_rename(admin, fake):
    pal = _member(admin, 2, "pal", BASIC)
    jellyfin.sync()
    account = next(u for u in fake.users.values() if u["Name"] == "pal")
    account["Name"] = "renamed"
    assert jellyfin.sync().created == []
    assert users.get(pal.id).jellyfin_id == account["Id"]


def test_failed_lockdown_rolls_back_and_retries(admin, fake, monkeypatch):
    _member(admin, 2, "pal", BASIC)
    real = jellyfin._call

    def broken(method, path, **kw):
        if path.endswith("/Policy"):
            raise RuntimeError("jellyfin down")
        return real(method, path, **kw)

    monkeypatch.setattr(jellyfin, "_call", broken)
    with pytest.raises(RuntimeError):
        jellyfin.sync()
    assert all(u["Name"] != "pal" for u in fake.users.values())
    monkeypatch.setattr(jellyfin, "_call", real)
    created = jellyfin.sync().created
    assert [user.name for user, _ in created] == ["pal"]
    assert fake.policy("pal")["EnableAllFolders"] is False


def test_failed_library_does_not_stop_account_sync(admin, fake, monkeypatch):
    pal = _member(admin, 2, "pal", BASIC)
    real = jellyfin._call

    def reject_pal_library(method, path, **kw):
        if method == "POST" and path == "/Library/VirtualFolders" and kw["params"]["name"] == "pal":
            raise AppError("jellyfin POST /Library/VirtualFolders -> 400 bad path")
        return real(method, path, **kw)

    monkeypatch.setattr(jellyfin, "_call", reject_pal_library)
    result = jellyfin.sync()
    assert any("library pal could not be created" in c for c in result.conflicts)
    assert [user.name for user, _ in result.created] == ["pal"]
    assert users.get(pal.id).jellyfin_id is not None


def test_purged_user_hidden_from_list(admin, fake):
    pal = _member(admin, 2, "pal", BASIC)
    accounts.purge(admin, pal)
    assert [row["name"] for row in jobs.stats()] == ["boss"]
    assert jobs.stats(pal.id)[0]["purged_at"] is not None


def test_save_and_delete_trigger_library_refresh(admin, fake, monkeypatch):
    pal = _member(admin, 2, "pal", BASIC)
    home = libraries.default_for(pal.id)
    track = Track(source_url="u", artist="Artist", album="Album", title="Hit")

    def fake_save(t, lib_name):
        dest = storage.target(storage.library_root(config.LIBRARY_ROOT, lib_name), t, ".opus")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"audio")
        return dest

    monkeypatch.setattr(pipeline, "save", fake_save)
    job = jobs.create(pal.id, home.id, 1, track)
    accounts.save_song(pal, job)

    bot = FakeBot()
    asyncio.run(bot_jellyfin.sync_if_changed(bot))
    folder_id = fake.folder_id("pal")
    assert folder_id in fake.refreshed
    assert fake.policy("pal")["EnabledFolders"] == [folder_id]

    fake.refreshed.clear()
    accounts.delete_song(pal, job)
    asyncio.run(bot_jellyfin.sync_if_changed(bot))
    assert fake.refreshed == [folder_id]


def test_unrelated_audit_does_not_trigger_sync(admin, fake):
    pal = _member(admin, 2, "pal", BASIC)
    jellyfin.sync()
    audit.changed.clear()
    audit.take_dirty()
    accounts.set_quota(admin, pal, "500M")
    accounts.set_limit(admin, pal, "10 1d")
    accounts.create_invite(admin, BASIC, 7)
    assert not audit.changed.is_set()


def test_manual_sync_runs_full_refresh(admin, fake):
    jellyfin.sync(refresh=True)
    assert fake.full_refreshes == 1


def test_password_falls_back_to_reset_then_set(admin, fake, monkeypatch):
    pal = _member(admin, 2, "pal", BASIC)
    jellyfin.sync()
    real = jellyfin._call
    calls = []

    def require_reset(method, path, **kw):
        if (method, path) == ("POST", "/Users/Password"):
            body = kw["json"]
            calls.append(body)
            if not body.get("ResetPassword") and not any(c.get("ResetPassword") for c in calls[:-1]):
                raise AppError("jellyfin POST /Users/Password -> 400 wrong password")
            if body.get("ResetPassword"):
                return None
        return real(method, path, **kw)

    monkeypatch.setattr(jellyfin, "_call", require_reset)
    jellyfin.set_password(users.get(pal.id), "brandnew")
    assert calls == [
        {"CurrentPw": "", "NewPw": "brandnew"},
        {"ResetPassword": True},
        {"CurrentPw": "", "NewPw": "brandnew"},
    ]
    account = next(u for u in fake.users.values() if u["Name"] == "pal")
    assert fake.passwords[account["Id"]] == "brandnew"


def test_item_refresh_falls_back_to_full_refresh_and_requeues_on_outage(admin, fake, monkeypatch):
    pal = _member(admin, 2, "pal", BASIC)
    jellyfin.sync()
    home = libraries.default_for(pal.id)
    real = jellyfin._call

    def fail_item(method, path, **kw):
        if method == "POST" and path.startswith("/Items/") and path.endswith("/Refresh"):
            raise AppError("jellyfin POST /Items/.../Refresh -> 404 not found")
        return real(method, path, **kw)

    monkeypatch.setattr(jellyfin, "_call", fail_item)
    assert jellyfin.refresh({home.id}, set()) == 1
    assert fake.full_refreshes == 1

    def offline(method, path, **kw):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(jellyfin, "_call", offline)
    assert jellyfin.refresh({home.id}, set()) == 0
    assert audit.take_dirty() == ({home.id}, set())


def test_add_folder_waits_for_item_id(admin, fake, monkeypatch):
    monkeypatch.setattr(jellyfin, "FOLDER_WAIT_SECONDS", 0)
    real = jellyfin._call
    polls = {"n": 0}

    def delayed_id(method, path, **kw):
        result = real(method, path, **kw)
        if (method, path) == ("GET", "/Library/VirtualFolders") and "boss" in fake.folders:
            polls["n"] += 1
            if polls["n"] == 1:
                return [{**f, "ItemId": None} if f["Name"] == "boss" else f for f in result]
        return result

    monkeypatch.setattr(jellyfin, "_call", delayed_id)
    result = jellyfin.sync()
    assert result.conflicts == []
    assert libraries.by_name("boss").jellyfin_id == fake.folder_id("boss")
