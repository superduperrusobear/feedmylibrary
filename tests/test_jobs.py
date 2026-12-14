from core.models import Track
from database import jobs, libraries


def _job(admin, chat_id=1):
    return jobs.create(admin.id, libraries.default_for(admin.id).id, chat_id, Track(source_url="u", title="Song"))


def test_roundtrip(admin):
    job = _job(admin)
    assert jobs.get(job.id) == job
    assert job.status == jobs.PENDING


def test_updates(admin):
    job = _job(admin)
    jobs.set_track(job, Track(source_url="u", artist="A"))
    jobs.set_status(job, jobs.FAILED, "boom")
    jobs.set_message(job, 42)
    assert jobs.get(job.id) == job
    assert jobs.by_message(1, 42) == job
    assert jobs.by_message(2, 42) is None


def test_latest_open_skips_closed(admin):
    first, second = _job(admin), _job(admin)
    jobs.set_status(second, jobs.SAVED)
    assert jobs.latest_open(admin.id).id == first.id


def test_saved_size_and_stats(admin, tmp_path):
    file = tmp_path / "song.opus"
    file.write_bytes(b"x" * 1000)
    job = _job(admin)
    jobs.set_saved(job, [file])
    assert jobs.used_bytes(admin.id) == 1000
    row = jobs.stats(admin.id)[0]
    assert (row["used_bytes"], row["downloads"], row["saved"]) == (1000, 1, 1)


def test_claim_saving_is_atomic_and_reset_stuck_recovers(admin):
    job = _job(admin)
    assert jobs.claim_saving(job) is True
    assert jobs.claim_saving(job) is False
    jobs.reset_stuck()
    assert jobs.get(job.id).status == jobs.FAILED
    assert jobs.claim_saving(jobs.get(job.id)) is True


def test_missing(env):
    assert jobs.get(999) is None
