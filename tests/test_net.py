import socket

import pytest

import config
from core import net, probe
from core.errors import AppError


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/file.mp3",
        "http://localhost/admin",
        "http://jellyfin:8096/Users",
        "http://127.0.0.1:8096/",
        "http://10.0.0.5/secret",
        "http://172.16.0.1/secret",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://100.64.0.1/",
    ],
)
def test_blocks_private_and_non_http_urls(url):
    with pytest.raises(AppError):
        net.require_public_url(url)


def test_blocks_domain_resolving_to_private_ip(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.50", port))],
    )
    with pytest.raises(AppError, match="not allowed"):
        net.require_public_url("https://rebind.example.com/video")


def test_normalizes_social_embed_domains(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.244.42.1", port))],
    )
    assert net.require_public_url("https://fxtwitter.com/user/status/123") == "https://x.com/user/status/123"
    assert net.require_public_url("https://fixupx.com/user/status/123") == "https://x.com/user/status/123"
    assert net.require_public_url("https://ddinstagram.com/reel/abc/") == "https://www.instagram.com/reel/abc/"


def test_allows_public_ip_and_domain(monkeypatch):
    assert net.require_public_url("https://1.1.1.1/test") == "https://1.1.1.1/test"
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    assert net.require_public_url("https://example.com/watch?v=1") == "https://example.com/watch?v=1"


def test_ytdlp_opts_optional_cookies_and_proxy(tmp_path, monkeypatch):
    import io
    from yt_dlp import YoutubeDL

    missing = tmp_path / "cookies.txt"
    monkeypatch.setattr(config, "COOKIES_FILE", missing)
    monkeypatch.setattr(config, "YTDLP_PROXY", "")
    opts = probe.ytdlp_opts()
    assert opts["socket_timeout"] == 30
    assert "cookiefile" not in opts and "proxy" not in opts

    content = "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tFALSE\t0\tfoo\tbar\n"
    missing.write_text(content)
    monkeypatch.setattr(config, "YTDLP_PROXY", "socks5://127.0.0.1:1080")
    opts = probe.ytdlp_opts()
    assert isinstance(opts["cookiefile"], io.StringIO)
    assert opts["proxy"] == "socks5://127.0.0.1:1080"
    with YoutubeDL(opts) as ydl:
        assert [(c.domain, c.name, c.value) for c in ydl.cookiejar] == [(".example.com", "foo", "bar")]
    assert missing.read_text() == content


def test_probe_rejects_livestreams(monkeypatch):
    class FakeYDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def extract_info(self, url, download=False):
            return {"title": "Live Radio", "is_live": True}

    monkeypatch.setattr(net, "require_public_url", lambda url: url)
    monkeypatch.setattr(probe, "YoutubeDL", FakeYDL)
    with pytest.raises(AppError, match="livestreams are not supported"):
        probe.probe("https://example.com/live")


def test_downloader_handles_silent_max_filesize_abort(tmp_path, monkeypatch):
    from core import downloader

    class FakeYDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def extract_info(self, url, download=True):
            return {"id": "abc", "requested_downloads": []}

    monkeypatch.setattr(net, "require_public_url", lambda url: url)
    monkeypatch.setattr(downloader, "YoutubeDL", FakeYDL)
    with pytest.raises(AppError, match="exceeds size or quota limit"):
        downloader.download("https://example.com/big", tmp_path, max_filesize=100)
