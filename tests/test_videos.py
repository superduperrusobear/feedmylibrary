from pathlib import Path

import pytest

import config
from core import accounts, downloader, probe, videos
from core.errors import AppError
from database import db, jobs, settings, stats, users
from database import videos as video_rows
from database.users import PRIVILEGED

INFO = {"id": "abc", "title": "Clip", "requested_formats": [{"filesize": 600}, {"filesize": 400}]}


@pytest.fixture
def pal(admin):
    token, _ = accounts.create_invite(admin, PRIVILEGED, 7)
    return accounts.join(token, 2, "pal")


@pytest.fixture
def fake_download(monkeypatch, tmp_path):
    def download_video(url, dest_dir, max_filesize=None):
        path = dest_dir / "abc.mp4"
        path.write_bytes(b"x" * 1000)
        return path

    monkeypatch.setattr(probe, "probe", lambda url, fmt=None: dict(INFO))
    monkeypatch.setattr(downloader, "download_video", download_video)


def test_requires_permission(pal, fake_download):
    with pytest.raises(AppError, match="insufficient permissions"):
        videos.fetch(pal, "u")


def test_default_lease_and_storage(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    fetched = videos.fetch(pal, "u")
    video = fetched.video
    assert video.size == 1000 and Path(video.path).exists()
    assert Path(video.path).parent == config.VIDEO_ROOT / "pal"
    assert video.expires_at > db.now()
    assert accounts.used_bytes(pal.id) == 1000
    assert stats.server()["storage"] == 1000
    assert videos.default_lease() == 4 * 3600


def test_no_lease_is_not_kept(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    videos.set_access(admin, pal, False, ["no", "lease"])
    fetched = videos.fetch(pal, "u")
    assert fetched.video is None and fetched.path.exists()
    assert video_rows.stored_for(pal.id) == []


def test_infinite_lease(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    videos.set_access(admin, pal, False, ["lease", "inf"])
    assert videos.fetch(pal, "u").video.expires_at is None


def test_video_limit_and_shared_quota(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    videos.set_access(admin, pal, False, ["500"])
    with pytest.raises(AppError, match="video too large"):
        videos.fetch(pal, "u")
    videos.set_access(admin, pal, False, ["no", "limit"])
    videos.set_access(admin, pal, False, ["quota", "900"])
    with pytest.raises(AppError, match="video quota exceeded"):
        videos.fetch(pal, "u")
    videos.set_access(admin, pal, False, ["no", "quota"])
    accounts.set_quota(admin, pal, "900")
    with pytest.raises(AppError, match="quota exceeded"):
        videos.fetch(pal, "u")


def test_rolling_download_limit_covers_videos_and_audio(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    videos.set_access(admin, pal, False, ["no", "lease"])
    accounts.set_limit(admin, pal, "1 1d")
    fetched = videos.fetch(pal, "u")
    fetched.path.unlink(missing_ok=True)
    with pytest.raises(AppError, match="limit reached 1 / 1 per 1d"):
        videos.fetch(pal, "u")
    from core.models import Track
    from database import libraries
    job = jobs.create(pal.id, libraries.default_for(pal.id).id, 1, Track(source_url="u"))
    with pytest.raises(AppError, match="limit reached 1 / 1 per 1d"):
        accounts.save_song(pal, job)


def test_actual_downloaded_size_enforces_quota(admin, pal, monkeypatch):
    videos.set_access(admin, pal, False, [])
    accounts.set_quota(admin, pal, "900")
    monkeypatch.setattr(probe, "probe", lambda url, fmt=None: {"id": "abc", "title": "Clip"})
    staged = []

    def download_video(url, dest_dir, max_filesize=None):
        path = dest_dir / "abc.mp4"
        path.write_bytes(b"x" * 1000)
        staged.append(path)
        return path

    monkeypatch.setattr(downloader, "download_video", download_video)
    with pytest.raises(AppError, match="quota exceeded"):
        videos.fetch(pal, "u")
    assert not staged[0].exists()


def test_sweep_expires(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    video = videos.fetch(pal, "u").video
    db.execute("UPDATE videos SET expires_at = ? WHERE id = ?", db.ago(60), video.id)
    assert videos.sweep() == 1
    assert video_rows.get(video.id).status == video_rows.EXPIRED
    assert not Path(video.path).exists()
    assert config.VIDEO_ROOT.exists()


def test_delete_owned_only(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    video = videos.fetch(pal, "u").video
    with pytest.raises(AppError, match="video not found"):
        videos.delete(admin, video.id)
    videos.delete(pal, video.id)
    assert video_rows.get(video.id).status == video_rows.DELETED


def test_default_lease_setting(admin):
    assert videos.set_default_lease(admin, "15d") == 15 * 86400
    assert videos.set_default_lease(admin, None) == videos.NO_LEASE
    assert settings.get(settings.VIDEO_LEASE) == "0"
    with pytest.raises(AppError, match="usage"):
        videos.set_default_lease(admin, "soon")


def test_access_toggle_and_usage(admin, pal):
    videos.set_access(admin, pal, False, [])
    assert videos.allowed(users.get(pal.id))
    videos.set_access(admin, pal, True, [])
    assert not videos.allowed(users.get(pal.id))
    with pytest.raises(AppError, match="usage"):
        videos.set_access(admin, pal, False, ["lease", "soon"])


def test_purge_removes_videos(admin, pal, fake_download):
    videos.set_access(admin, pal, False, [])
    video = videos.fetch(pal, "u").video
    accounts.purge(admin, pal)
    assert video_rows.get(video.id).status == video_rows.DELETED
    assert not Path(video.path).exists()
    assert jobs.stats(pal.id)[0]["used_bytes"] == 0


def test_pick_is_bound_to_owner():
    import asyncio
    from types import SimpleNamespace
    from bot import videos as bot_videos

    class Msg:
        async def reply_text(self, *args, **kwargs):
            return None

    ctx = SimpleNamespace(bot_data={})
    asyncio.run(bot_videos.offer_choice(Msg(), ctx, 10, "https://example.com/a", {}))
    assert bot_videos.take_pick(ctx, 99, 1) is None
    assert bot_videos.take_pick(ctx, 10, 1) == ("https://example.com/a", {})
    assert bot_videos.take_pick(ctx, 10, 1) is None
