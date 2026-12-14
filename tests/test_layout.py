import importlib
from pathlib import Path

import pytest

import config
from core import accounts, layout
from database.users import PRIVILEGED

PATH_KEYS = ("LIBRARY_ROOT", "VIDEO_ROOT", "VERSIONS_ROOT", "JELLYFIN_MEDIA_PATH", "JELLYFIN_MUSIC_PATH", "JELLYFIN_VIDEO_PATH")


@pytest.fixture
def reload_config(monkeypatch):
    def load(**env):
        for key in PATH_KEYS + ("MEDIA_DIR",):
            monkeypatch.setenv(key, env.get(key, ""))
        return importlib.reload(config)

    yield load
    monkeypatch.undo()
    importlib.reload(config)


def test_everything_from_one_folder(reload_config):
    cfg = reload_config(MEDIA_DIR="/media")
    assert (cfg.LIBRARY_ROOT, cfg.VIDEO_ROOT, cfg.VERSIONS_ROOT) == (Path("/media/music"), Path("/media/videos"), Path("/media/.versions"))
    assert (cfg.JELLYFIN_MUSIC_PATH, cfg.JELLYFIN_VIDEO_PATH) == ("/media/music", "/media/videos")


def test_jellyfin_mounted_elsewhere(reload_config):
    cfg = reload_config(MEDIA_DIR="/data/media", JELLYFIN_MEDIA_PATH="/media")
    assert cfg.LIBRARY_ROOT == Path("/data/media/music")
    assert (cfg.JELLYFIN_MUSIC_PATH, cfg.JELLYFIN_VIDEO_PATH) == ("/media/music", "/media/videos")


def test_explicit_paths_win(reload_config):
    cfg = reload_config(MEDIA_DIR="/media", LIBRARY_ROOT="/elsewhere/tracks", JELLYFIN_MUSIC_PATH="/jf/tracks")
    assert cfg.LIBRARY_ROOT == Path("/elsewhere/tracks") and cfg.JELLYFIN_MUSIC_PATH == "/jf/tracks"
    assert cfg.VIDEO_ROOT == Path("/media/videos")


def test_repair_creates_missing_folders(admin):
    token, _ = accounts.create_invite(admin, PRIVILEGED, 7)
    accounts.join(token, 2, "pal")
    accounts.create_library(admin, "mix", "public")
    assert layout.problems() == []
    assert layout.repair() > 0
    assert (config.LIBRARY_ROOT / "mix").is_dir() and (config.LIBRARY_ROOT / "pal").is_dir()
    assert (config.VIDEO_ROOT / "boss").is_dir()
    assert layout.repair() == 0


def test_unwritable_root_is_reported(env, monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setattr(config, "LIBRARY_ROOT", blocker / "music")
    assert any(problem.startswith("music:") for problem in layout.problems())


@pytest.mark.parametrize("value", ["/mnt/cloudstack/media:/media/music", "media/music", "C:/media/music"])
def test_bad_jellyfin_path_is_reported(env, monkeypatch, value):
    monkeypatch.setattr(config, "JELLYFIN_MUSIC_PATH", value)
    assert not any(problem.startswith("jellyfin music:") for problem in layout.problems())
    monkeypatch.setattr(config, "JELLYFIN_URL", "http://jellyfin:8096")
    monkeypatch.setattr(config, "JELLYFIN_API_KEY", "key")
    assert any(problem.startswith("jellyfin music:") for problem in layout.problems())
