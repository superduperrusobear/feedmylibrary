import itertools

import pytest

import config
from core import accounts, jellyfin, videos
from core.errors import AppError
from database import libraries, users
from database.users import BASIC, PRIVILEGED

PROVIDERS = {"AuthenticationProviderId": "default-auth", "PasswordResetProviderId": "default-reset"}


class FakeJellyfin:
    def __init__(self):
        self.ids = itertools.count(1)
        self.users = {}
        self.folders = {}
        self.passwords = {}

    def add_user(self, name, admin=False):
        user_id = f"u{next(self.ids)}"
        self.users[user_id] = {"Id": user_id, "Name": name, "Policy": {**PROVIDERS, "IsAdministrator": admin, "EnableAllFolders": True, "EnabledFolders": [], "IsDisabled": False}}
        return self.users[user_id]

    def add_folder(self, name, collection, path):
        self.folders[name] = {"Name": name, "ItemId": f"f{next(self.ids)}", "CollectionType": collection, "Locations": [path]}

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
        raise AssertionError(f"unexpected {method} {path}")

    def policy(self, name):
        return next(u["Policy"] for u in self.users.values() if u["Name"] == name)

    def folder_id(self, name):
        return self.folders[name]["ItemId"]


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
    jellyfin.sync()
    assert "Movies" in fake.folders
    assert owner["Policy"]["IsAdministrator"] is True and owner["Policy"]["EnableAllFolders"] is True
    assert all(u["Name"] != "boss" for u in fake.users.values())


def test_reset_password(admin, fake):
    pal = _member(admin, 2, "pal", BASIC)
    jellyfin.sync()
    secret = jellyfin.reset_password(users.get(pal.id))
    account = next(u for u in fake.users.values() if u["Name"] == "pal")
    assert fake.passwords[account["Id"]] == secret
    with pytest.raises(AppError, match="no jellyfin account"):
        jellyfin.reset_password(admin)


def test_default_library_stays_on_empty(admin, fake):
    accounts.delete_library(admin, "boss")
    jellyfin.sync()
    assert "boss" in fake.folders
    assert libraries.default_for(admin.id) is not None


def test_stores_id_and_links_existing(admin, fake):
    existing = fake.add_user("pal")
    pal = _member(admin, 2, "pal", BASIC)
    assert jellyfin.sync().created == []
    assert users.get(pal.id).jellyfin_id == existing["Id"]
    assert existing["Policy"]["EnableAllFolders"] is False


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
