import importlib
from pathlib import Path

import pytest

import config
from core import accounts, layout
from database.users import PRIVILEGED


@pytest.fixture
def reload_config(monkeypatch):
    def load(**env):
        for key in ("MEDIA_DIR", "JELLYFIN_MEDIA_PATH"):
            monkeypatch.setenv(key, env.get(key, ""))
        return importlib.reload(config)

    yield load
    monkeypatch.undo()
    importlib.reload(config)


def test_everything_from_one_folder(reload_config):
    cfg = reload_config(MEDIA_DIR="/media")
    assert (cfg.LIBRARY_ROOT, cfg.VIDEO_ROOT) == (Path("/media/music"), Path("/media/videos"))
    assert (cfg.JELLYFIN_MUSIC_PATH, cfg.JELLYFIN_VIDEO_PATH) == ("/media/music", "/media/videos")


def test_jellyfin_mounted_elsewhere(reload_config):
    cfg = reload_config(MEDIA_DIR="/data/media", JELLYFIN_MEDIA_PATH="/media")
    assert cfg.LIBRARY_ROOT == Path("/data/media/music")
    assert (cfg.JELLYFIN_MUSIC_PATH, cfg.JELLYFIN_VIDEO_PATH) == ("/media/music", "/media/videos")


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


def test_clean_staging_keeps_ndignore(admin):
    layout.repair()
    part = config.LIBRARY_ROOT / ".incoming" / "leftover.part"
    part.write_bytes(b"partial")
    assert layout.clean_staging() == 1
    assert not part.exists()
    assert (config.LIBRARY_ROOT / ".incoming" / ".ndignore").exists()
