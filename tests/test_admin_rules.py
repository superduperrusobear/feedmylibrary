import pytest

from core import accounts, downloader, probe, videos
from core.errors import AppError
from core.models import Track
from database import jobs, libraries, users

INFO = {"id": "abc", "title": "Clip", "requested_formats": [{"filesize": 1000}]}


def _job(admin, size=0):
    return jobs.create(admin.id, libraries.default_for(admin.id).id, 1, Track(source_url="u", size=size))


def test_admin_quota_applies(admin):
    accounts.set_quota(admin, admin, "100")
    jobs.set_saved(_job(admin), [])
    jobs.db.execute("UPDATE jobs SET size = 100 WHERE user_id = ?", admin.id)
    with pytest.raises(AppError, match="quota exceeded"):
        accounts.save_song(admin, _job(admin))


def test_admin_rate_limit_applies(admin):
    accounts.set_limit(admin, admin, "1 1d")
    jobs.set_saved(_job(admin), [])
    with pytest.raises(AppError, match="limit reached"):
        accounts.save_song(admin, _job(admin))


def test_admin_goes_through_review(admin):
    accounts.set_max_size(admin, "1M")
    with pytest.raises(accounts.ReviewRequired):
        accounts.save_song(admin, _job(admin, size=50 * 1024**2))


def test_admin_cannot_remove_self(admin):
    for action in (accounts.halt, accounts.purge, accounts.resume):
        with pytest.raises(AppError, match="cannot remove the admin"):
            action(admin, admin)
    with pytest.raises(AppError, match="cannot remove the admin"):
        accounts.set_role(admin, admin, "basic")
    assert users.get(admin.id).admin


def test_admin_video_follows_lease_and_limit(admin, monkeypatch):
    def download_video(url, dest_dir):
        path = dest_dir / "abc.mp4"
        path.write_bytes(b"x" * 1000)
        return path

    monkeypatch.setattr(probe, "probe", lambda url, fmt=None: dict(INFO))
    monkeypatch.setattr(downloader, "download_video", download_video)
    assert videos.fetch(admin, "u").video.expires_at is not None
    videos.set_access(admin, admin, False, ["limit", "500"])
    with pytest.raises(AppError, match="video too large"):
        videos.fetch(admin, "u")
