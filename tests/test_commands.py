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
