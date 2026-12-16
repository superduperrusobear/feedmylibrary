import pytest

import config
from core import accounts
from database import audit, db


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "LIBRARY_ROOT", tmp_path / "music")
    monkeypatch.setattr(config, "VIDEO_ROOT", tmp_path / "videos")
    monkeypatch.setattr(config, "COOKIES_FILE", tmp_path / "cookies.txt")
    monkeypatch.setattr(config, "COOKIES_DIR", tmp_path / "cookies")
    audit.changed.clear()
    audit.take_dirty()
    db.init()
    return tmp_path


@pytest.fixture
def admin(env):
    return accounts.bootstrap_admin(1, "boss")
