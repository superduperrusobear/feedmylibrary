from pathlib import Path

import pytest

import config
from core import accounts, storage
from core.accounts import ApprovalRequired
from core.errors import AppError
from core.models import Track
from database import audit, invites, jobs, libraries, users
from database.libraries import CONTRIBUTOR, OWNER, SUBSCRIBER
from database.users import BASIC, PRIVILEGED


def _member(admin, telegram_id, name, role):
    token, _ = accounts.create_invite(admin, role, 7)
    return accounts.join(token, telegram_id, name)


def _saved_song(user, library, title="Song"):
    track = Track(source_url="u", artist="Artist", album="Album", title=title)
    job = jobs.create(user.id, library.id, 1, track)
    path = storage.target(storage.library_root(config.LIBRARY_ROOT, library.name), track, ".opus")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 100)
    jobs.set_saved(job, [path])
    return job


def test_default_library(admin):
    library = libraries.default_for(admin.id)
    assert (library.name, library.public, library.is_default) == ("boss", False, True)
    assert libraries.member_role(library.id, admin.id) == OWNER
    assert accounts.bootstrap_admin(1, "boss").id == admin.id


def test_invite_single_use_and_expiry(admin):
    token, _ = accounts.create_invite(admin, BASIC, 7)
    accounts.join(token, 2, "a")
    with pytest.raises(AppError, match="invalid or expired invite"):
        accounts.join(token, 3, "b")
    expired, _ = invites.create(BASIC, admin.id, 0)
    with pytest.raises(AppError, match="invalid or expired invite"):
        accounts.join(expired, 4, "c")


def test_unique_names(admin):
    assert _member(admin, 2, "boss", BASIC).name == "boss2"
    assert _member(admin, 3, "two words!", BASIC).name == "twowords"


def test_create_library_rules(admin):
    kid = _member(admin, 2, "kid", BASIC)
    with pytest.raises(AppError, match="insufficient permissions"):
        accounts.create_library(kid, "mix", "public")
    with pytest.raises(AppError, match="usage"):
        accounts.create_library(admin, "bad name", "public")
    accounts.create_library(admin, "mix", "public")
    with pytest.raises(AppError, match="name taken"):
        accounts.create_library(admin, "MIX", "private")


def test_private_library_is_hidden(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    accounts.create_library(admin, "secret", "private")
    with pytest.raises(AppError, match="library not found"):
        accounts.subscribe(pal, "secret")
    with pytest.raises(AppError, match="library not found"):
        accounts.writable_library(pal, "secret")


def test_subscribe_and_unsubscribe(admin):
    kid = _member(admin, 2, "kid", BASIC)
    accounts.create_library(admin, "mix", "public")
    library = accounts.subscribe(kid, "mix")
    assert libraries.member_role(library.id, kid.id) == SUBSCRIBER
    assert {row["name"] for row in libraries.listing(kid.id)} == {"kid", "mix"}
    with pytest.raises(AppError, match="insufficient permissions"):
        accounts.writable_library(kid, "mix")
    accounts.unsubscribe(kid, "mix")
    assert libraries.member_role(library.id, kid.id) is None
    with pytest.raises(AppError, match="you own"):
        accounts.unsubscribe(admin, "mix")


def test_push_request_flow(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    library = accounts.create_library(admin, "mix", "public")
    with pytest.raises(ApprovalRequired) as info:
        accounts.writable_library(pal, "mix")
    assert info.value.owner.id == admin.id
    with pytest.raises(AppError, match="still waiting"):
        accounts.writable_library(pal, "mix")
    with pytest.raises(AppError, match="insufficient permissions"):
        accounts.decide_request(pal, info.value.request.id, True)
    accounts.decide_request(admin, info.value.request.id, True)
    assert libraries.member_role(library.id, pal.id) == CONTRIBUTOR
    assert accounts.writable_library(pal, "mix").id == library.id
    with pytest.raises(AppError, match="already allowed"):
        accounts.decide_request(admin, info.value.request.id, False)


def test_denied_request(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    accounts.create_library(admin, "mix", "public")
    with pytest.raises(ApprovalRequired) as info:
        accounts.writable_library(pal, "mix")
    accounts.decide_request(admin, info.value.request.id, False)
    with pytest.raises(ApprovalRequired):
        accounts.writable_library(pal, "mix")


def test_delete_rules(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    kid = _member(admin, 3, "kid", BASIC)
    mix = accounts.create_library(admin, "mix", "public")
    libraries.add_member(mix.id, pal.id, CONTRIBUTOR)
    pushed = _saved_song(pal, mix)
    kid_song = _saved_song(kid, libraries.default_for(kid.id))
    with pytest.raises(AppError, match="insufficient permissions"):
        accounts.delete_song(admin, kid_song)
    with pytest.raises(AppError, match="insufficient permissions"):
        accounts.delete_song(kid, pushed)
    accounts.delete_song(admin, pushed)
    assert jobs.get(pushed.id).status == jobs.DELETED
    assert not any(Path(p).exists() for p in pushed.paths)
    accounts.delete_song(kid, kid_song)
    assert [row["action"] for row in audit.recent(2)] == [audit.DELETE, audit.DELETE]


def test_delete_library(admin):
    mix = accounts.create_library(admin, "mix", "public")
    song = _saved_song(admin, mix)
    home_song = _saved_song(admin, libraries.default_for(admin.id))
    library, count = accounts.delete_library(admin, "boss")
    assert (library.is_default, count, jobs.get(home_song.id).status) == (True, 1, jobs.DELETED)
    assert libraries.default_for(admin.id) is not None
    assert accounts.delete_library(admin, "mix")[1] == 1
    assert jobs.get(song.id).status == jobs.DELETED
    assert libraries.by_name("mix") is None
    assert not storage.library_root(config.LIBRARY_ROOT, "mix").exists()
    accounts.create_library(admin, "mix", "public")


def test_halt_resume_and_quota(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    accounts.halt(admin, pal)
    assert not users.get(pal.id).active
    accounts.resume(admin, pal)
    assert users.get(pal.id).active
    with pytest.raises(AppError, match="cannot remove the admin"):
        accounts.halt(admin, admin)

    home = libraries.default_for(pal.id)
    _saved_song(pal, home)
    accounts.set_quota(admin, pal, "100")
    job = jobs.create(pal.id, home.id, 1, Track(source_url="u"))
    with pytest.raises(AppError, match="quota exceeded 100B / 100B used"):
        accounts.save_song(pal, job)
    accounts.set_quota(admin, pal, None)
    assert users.get(pal.id).quota_bytes is None


def test_purge(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    mix = accounts.create_library(admin, "mix", "public")
    libraries.add_member(mix.id, pal.id, CONTRIBUTOR)
    own = _saved_song(pal, libraries.default_for(pal.id))
    pushed = _saved_song(pal, mix, title="Pushed")
    assert accounts.purge(admin, pal) == 2
    assert not users.get(pal.id).active
    assert all(jobs.get(job.id).status == jobs.DELETED for job in (own, pushed))
    assert not storage.library_root(config.LIBRARY_ROOT, "pal").exists()
    assert libraries.member_ids(pal.id) == []


def test_members_and_kick(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    mix = accounts.create_library(admin, "mix", "public")
    libraries.add_member(mix.id, pal.id, CONTRIBUTOR)
    _, rows = accounts.members(admin, "mix")
    assert rows == [{"name": "boss", "role": OWNER}, {"name": "pal", "role": CONTRIBUTOR}]
    with pytest.raises(AppError, match="insufficient permissions"):
        accounts.kick(pal, "mix", admin)
    accounts.kick(admin, "mix", pal)
    assert libraries.member_role(mix.id, pal.id) == SUBSCRIBER
    with pytest.raises(AppError, match="cannot push"):
        accounts.kick(admin, "mix", pal)


def test_invite_days_bounds(admin):
    for days in (0, 366, 8123456789):
        with pytest.raises(AppError, match="usage"):
            accounts.create_invite(admin, BASIC, days)


def test_find_huge_id(admin):
    assert users.find("99999999999999999999999") is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("15 day", (15, 86400)),
        ("15/day", (15, 86400)),
        ("3 per 12h", (3, 43200)),
        ("5 w", (5, 604800)),
        ("15 1D5M", (15, 86700)),
        ("15 M", (15, 60)),
        ("2 1d12h r", (2, 129600)),
        ("10 30m r", (10, 1800)),
        ("0 1d", None),
        ("15", None),
        ("lots", None),
    ],
)
def test_parse_limit(text, expected):
    assert accounts.parse_limit(text) == expected


def test_audio_max_size_and_audio_quota(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    home = libraries.default_for(pal.id)
    accounts.set_audio(admin, pal, False, ["50"])
    job = jobs.create(pal.id, home.id, 1, Track(source_url="u", size=100))
    with pytest.raises(AppError, match="audio too large"):
        accounts.save_song(pal, job)
    accounts.set_audio(admin, pal, False, ["no", "limit"])
    _saved_song(pal, home)
    accounts.set_audio(admin, pal, False, ["quota", "100"])
    with pytest.raises(AppError, match="audio quota exceeded"):
        accounts.save_song(pal, jobs.create(pal.id, home.id, 1, Track(source_url="u")))


def test_download_limit(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    home = libraries.default_for(pal.id)
    _saved_song(pal, home)
    accounts.set_limit(admin, pal, "1 day")
    job = jobs.create(pal.id, home.id, 1, Track(source_url="u"))
    with pytest.raises(AppError, match="limit reached 1 / 1 per 1d"):
        accounts.save_song(pal, job)
    accounts.set_limit(admin, pal, None)
    assert users.get(pal.id).limit_count is None


def test_role_change_demotes_contributions(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    mix = accounts.create_library(admin, "mix", "public")
    libraries.add_member(mix.id, pal.id, CONTRIBUTOR)
    accounts.set_role(admin, pal, "basic")
    assert users.get(pal.id).role == BASIC
    assert libraries.member_role(mix.id, pal.id) == SUBSCRIBER


def test_review_over_max_size(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    home = libraries.default_for(pal.id)
    accounts.set_max_size(admin, "1M")
    job = jobs.create(pal.id, home.id, 1, Track(source_url="u", size=50 * 1024**2))
    with pytest.raises(accounts.ReviewRequired):
        accounts.save_song(pal, job)
    jobs.set_status(job, jobs.REVIEW)
    with pytest.raises(AppError, match="insufficient permissions"):
        accounts.review(pal, job, True)
    _, owner = accounts.review(admin, job, False)
    assert (owner.id, jobs.get(job.id).status) == (pal.id, jobs.FAILED)
    accounts.set_max_size(admin, None)
    assert accounts.max_size() is None


def test_migration_adds_columns(env):
    from database import db
    with db.connect() as conn:
        conn.execute("ALTER TABLE jobs DROP COLUMN saved_at")
    db.init()
    with db.connect() as conn:
        assert "saved_at" in {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}


def test_window_label():
    assert [accounts.window_label(s) for s in (60, 86700, 129600, 604800)] == ["1m", "1d5m", "1d12h", "1w"]


def test_server_stats(admin):
    from database import stats
    pal = _member(admin, 2, "pal", PRIVILEGED)
    _saved_song(pal, libraries.default_for(pal.id), title="Last")
    accounts.set_limit(admin, pal, "5 1d")
    result = stats.server()
    assert (result["users"], result["songs"], result["downloads"], result["storage"]) == (2, 1, 1, 100)
    assert (result["admin"], result["limited"], result["last"]["track"].title, result["last"]["user"]) == ("boss", 1, "Last", "pal")


def test_timed_halt(admin):
    from database import db
    pal = _member(admin, 2, "pal", PRIVILEGED)
    accounts.halt(admin, pal, "15d")
    halted = users.get(pal.id)
    assert not halted.active and halted.halted_until > db.now()
    assert pal.id not in {user.id for user in users.active()}
    db.execute("UPDATE users SET halted_until = ? WHERE id = ?", db.ago(60), pal.id)
    assert users.get(pal.id).active
    assert pal.id in {user.id for user in users.active()}
    with pytest.raises(AppError, match="usage"):
        accounts.halt(admin, pal, "soon")


def test_indefinite_halt_and_purge_stays_halted(admin):
    from database import db
    pal = _member(admin, 2, "pal", PRIVILEGED)
    accounts.halt(admin, pal)
    assert users.get(pal.id).halted_until is None and not users.get(pal.id).active
    accounts.halt(admin, pal, "1d")
    accounts.purge(admin, pal)
    db.execute("UPDATE users SET revoked_at = revoked_at WHERE id = ?", pal.id)
    assert users.get(pal.id).halted_until is None and not users.get(pal.id).active


def test_kick_keeps_listening_remove_takes_it(admin):
    pal = _member(admin, 2, "pal", PRIVILEGED)
    secret = accounts.create_library(admin, "secret", "private")
    libraries.add_member(secret.id, pal.id, CONTRIBUTOR)
    accounts.kick(admin, "secret", pal)
    assert libraries.member_role(secret.id, pal.id) == SUBSCRIBER
    accounts.remove_member(admin, "secret", pal)
    assert libraries.member_role(secret.id, pal.id) is None
    with pytest.raises(AppError, match="cannot remove the owner"):
        accounts.remove_member(admin, "secret", admin)
