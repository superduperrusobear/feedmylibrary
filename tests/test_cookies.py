import asyncio
from types import SimpleNamespace

import pytest
from yt_dlp import YoutubeDL

from bot import commands
from core import cookies, probe
from core.errors import AppError

YT_COOKIE = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tyt123\n"
X_COOKIE = b"# Netscape HTTP Cookie File\n.x.com\tTRUE\t/\tTRUE\t0\tauth_token\tx456\n"


def test_multi_site_cookies_merge_and_remove(env):
    assert cookies.list_sources() == []
    assert cookies.merged_stream() is None

    assert cookies.save_source("youtube", YT_COOKIE) == ("youtube", 1)
    assert cookies.save_source("x", X_COOKIE) == ("x", 1)
    assert cookies.list_sources() == [("x", 1), ("youtube", 1)]

    with YoutubeDL(probe.ytdlp_opts()) as ydl:
        loaded = {(c.domain, c.name, c.value) for c in ydl.cookiejar}
    assert loaded == {(".youtube.com", "SID", "yt123"), (".x.com", "auth_token", "x456")}

    assert cookies.remove_source("x") == 1
    assert cookies.list_sources() == [("youtube", 1)]
    assert cookies.remove_source() == 1
    assert cookies.list_sources() == []


def test_rejects_invalid_cookie_files_and_names(env):
    with pytest.raises(AppError, match="letters, digits"):
        cookies.save_source("../evil", YT_COOKIE)
    with pytest.raises(AppError, match="no valid tab-separated"):
        cookies.save_source("x", b"not a cookie file at all")


def test_telegram_cookies_upload_and_remove(admin):
    class FakeFile:
        async def download_as_bytearray(self):
            return bytearray(X_COOKIE)

    class FakeDoc:
        file_name = "x_cookies.txt"
        file_size = len(X_COOKIE)

        async def get_file(self):
            return FakeFile()

    sent = []

    class FakeChat:
        async def send_message(self, **payload):
            sent.append(payload)

    class FakeMsg:
        document = FakeDoc()
        caption = "/cookies x"
        text = None
        reply_to_message = None
        deleted = False
        chat = FakeChat()

        async def delete(self):
            self.deleted = True

        async def reply_text(self, **payload):
            sent.append(payload)

    msg = FakeMsg()
    upd = SimpleNamespace(effective_message=msg)
    ctx = SimpleNamespace(args=None)
    asyncio.run(commands.on_cookies.__wrapped__(upd, ctx, admin))
    assert msg.deleted is True
    assert "saved cookies x (1 entries)" in sent[-1]["text"]
    assert cookies.list_sources() == [("x", 1)]

    msg2 = SimpleNamespace(
        document=None,
        text="/cookies no x",
        caption=None,
        reply_to_message=None,
        reply_text=msg.reply_text,
    )
    asyncio.run(commands.on_cookies.__wrapped__(SimpleNamespace(effective_message=msg2), SimpleNamespace(args=["no", "x"]), admin))
    assert cookies.list_sources() == []
