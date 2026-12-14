import pytest

import config
from core import accounts
from database import db


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "LIBRARY_ROOT", tmp_path / "library")
    monkeypatch.setattr(config, "VERSIONS_ROOT", tmp_path / "versions")
    monkeypatch.setattr(config, "VIDEO_ROOT", tmp_path / "videos")
    monkeypatch.setattr(config, "EXTRA_FORMATS", ("mp3",))
    db.init()
    return tmp_path


@pytest.fixture
def admin(env):
    return accounts.bootstrap_admin(1, "boss")
