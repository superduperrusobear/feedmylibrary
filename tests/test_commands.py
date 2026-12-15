import asyncio

import pytest

from bot import commands
from core import accounts, jellyfin
from core.errors import AppError
from database import users
from database.users import BASIC, PRIVILEGED


class Chat:
    def __init__(self):
        self.sent = []

    async def send_message(self, **payload):
        self.sent.append(payload)
        return payload


class Message:
    def __init__(self):
        self.replies = []
        self.deleted = False
        self.chat = Chat()

    async def reply_text(self, **payload):
        self.replies.append(payload)
        return payload

    async def delete(self):
        self.deleted = True


class Update:
    def __init__(self):
        self.effective_message = Message()


class Context:
    def __init__(self, *args):
        self.args = list(args)


def _run(handler, user, *args):
    update = Update()
    asyncio.run(handler.__wrapped__(update, Context(*args), user))
    return update.effective_message


@pytest.mark.parametrize("args", [("boss", "no", "delete"), ("boss", "no", "public"), ("boss", "no", "kick", "1")])
def test_lib_rejects_unsupported_negation(admin, args):
    with pytest.raises(AppError, match="usage"):
        _run(commands.on_lib, admin, *args)


@pytest.mark.parametrize("verb", ["basic", "priv", "purge"])
def test_user_rejects_unsupported_negation(admin, verb):
    token, _ = accounts.create_invite(admin, PRIVILEGED, 7)
    pal = accounts.join(token, 2, "pal")
    with pytest.raises(AppError, match="usage"):
        _run(commands.on_user, admin, str(pal.id), "no", verb)
    assert users.get(pal.id).role == PRIVILEGED and users.get(pal.id).active


def test_user_self_service_and_permissions(admin, monkeypatch):
    token, _ = accounts.create_invite(admin, BASIC, 7)
    pal = accounts.join(token, 2, "pal")

    msg = _run(commands.on_user, pal)
    assert "pal" in msg.replies[0]["text"]

    changed = []
    monkeypatch.setattr(jellyfin, "set_password", lambda u, pw: changed.append((u.id, pw)))
    msg = _run(commands.on_user, pal, "pass", "newsecret")
    assert changed == [(pal.id, "newsecret")]
    assert msg.deleted is True
    assert "password updated" in msg.chat.sent[0]["text"]

    with pytest.raises(AppError, match="insufficient permissions"):
        _run(commands.on_user, pal, "sync")
    with pytest.raises(AppError, match="insufficient permissions"):
        _run(commands.on_user, pal, str(admin.id))


def test_user_audio_and_video_shorthand_commands(admin):
    token, _ = accounts.create_invite(admin, BASIC, 7)
    pal = accounts.join(token, 2, "pal")

    _run(commands.on_user, admin, str(pal.id), "a", "500M")
    _run(commands.on_user, admin, str(pal.id), "a", "quota", "1G")
    _run(commands.on_user, admin, str(pal.id), "v", "50m")
    _run(commands.on_user, admin, str(pal.id), "v", "quota", "200M")
    updated = users.get(pal.id)
    assert updated.audio_max_bytes == 500 * 1024**2
    assert updated.audio_quota_bytes == 1024**3
    assert updated.video_max_bytes == 50 * 1024**2
    assert updated.video_quota_bytes == 200 * 1024**2

    _run(commands.on_user, admin, str(pal.id), "a", "no", "limit")
    _run(commands.on_user, admin, str(pal.id), "a", "no", "quota")
    _run(commands.on_user, admin, str(pal.id), "v", "no", "limit")
    _run(commands.on_user, admin, str(pal.id), "v", "no", "quota")
    cleared = users.get(pal.id)
    assert (cleared.audio_max_bytes, cleared.audio_quota_bytes, cleared.video_max_bytes, cleared.video_quota_bytes) == (None, None, None, None)


def test_card_button_edit_flow(admin):
    from types import SimpleNamespace
    from bot import cards
    from core.models import Track
    from database import jobs, libraries

    class FakeBot:
        def __init__(self):
            self.captions = []
            self.deleted = []

        async def edit_message_caption(self, **kw):
            self.captions.append(kw)

        async def delete_message(self, chat_id, message_id):
            self.deleted.append((chat_id, message_id))

    class FakeMsg:
        def __init__(self, text="", message_id=10):
            self.text = text
            self.chat_id = 1
            self.message_id = message_id
            self.reply_to_message = None
            self.replies = []

        async def reply_text(self, **kw):
            self.replies.append(kw)
            return SimpleNamespace(message_id=99)

    home = libraries.default_for(admin.id)
    mix = accounts.create_library(admin, "mix", "public")
    job = jobs.create(admin.id, home.id, 1, Track(source_url="https://example.com/1", artist="Old", title="Song"))
    jobs.set_message(job, 50)

    ctx = SimpleNamespace(bot=FakeBot(), user_data={})
    card_msg = FakeMsg()
    asyncio.run(cards.start_edit(card_msg, ctx, admin, job, "artist"))
    assert "Old" in card_msg.replies[0]["text"]

    upd = SimpleNamespace(effective_message=FakeMsg("New Artist"))
    asyncio.run(cards.on_text.__wrapped__(upd, ctx, admin))
    assert jobs.get(job.id).track.artist == "New Artist"
    assert (1, 99) in ctx.bot.deleted

    asyncio.run(cards.start_edit(card_msg, ctx, admin, jobs.get(job.id), "library"))
    assert "mix" in card_msg.replies[-1]["text"]
    upd_lib = SimpleNamespace(effective_message=FakeMsg("mix"))
    asyncio.run(cards.on_text.__wrapped__(upd_lib, ctx, admin))
    assert jobs.get(job.id).library_id == mix.id

    asyncio.run(cards.start_edit(card_msg, ctx, admin, jobs.get(job.id), "artist"))
    upd_clear = SimpleNamespace(effective_message=FakeMsg("-"))
    asyncio.run(cards.on_text.__wrapped__(upd_clear, ctx, admin))
    assert jobs.get(job.id).track.artist == ""
