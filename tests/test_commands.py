import asyncio

import pytest

from bot import commands
from core import accounts
from core.errors import AppError
from database import users
from database.users import PRIVILEGED


class Message:
    async def reply_text(self, **payload):
        return payload


class Update:
    effective_message = Message()


class Context:
    def __init__(self, *args):
        self.args = list(args)


def _run(handler, user, *args):
    asyncio.run(handler.__wrapped__(Update(), Context(*args), user))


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
