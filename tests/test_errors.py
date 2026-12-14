import pytest

from core.errors import AppError, as_app_error, is_permanent_ytdlp, short, stage, ytdlp_reason


def test_short_strips_ansi_and_prefix():
    raw = "\x1b[0;31mERROR:\x1b[0m unable to download video data: HTTP Error 403: Forbidden\nTraceback..."
    assert short(Exception(raw)) == "unable to download video data: HTTP Error 403: Forbidden"


def test_stage_wraps():
    with pytest.raises(AppError, match="^download failed$"):
        with stage("download"):
            raise RuntimeError("boom")


def test_stage_surfaces_known_ytdlp_errors():
    with pytest.raises(AppError, match="rate limited"):
        with stage("download"):
            raise RuntimeError("HTTP Error 429: Too Many Requests")
    with pytest.raises(AppError, match="login/cookies"):
        with stage("probe"):
            raise RuntimeError("Sign in to confirm you're not a bot. Use --cookies")


def test_permanent_vs_transient_ytdlp_errors():
    rate = RuntimeError("HTTP Error 429: Too Many Requests")
    bot = RuntimeError("Sign in to confirm you're not a bot")
    assert ytdlp_reason(rate) == "rate limited, try again shortly" and not is_permanent_ytdlp(rate)
    assert ytdlp_reason(bot) == "site requires login/cookies" and is_permanent_ytdlp(bot)


def test_stage_keeps_app_errors():
    with pytest.raises(AppError, match="^playlists are not supported$"):
        with stage("probe"):
            raise AppError("playlists are not supported")


def test_as_app_error():
    assert str(as_app_error(ValueError("x"))) == "something went wrong"
