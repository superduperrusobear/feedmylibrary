import pytest

from core.errors import AppError, as_app_error, short, stage


def test_short_strips_ansi_and_prefix():
    raw = "\x1b[0;31mERROR:\x1b[0m unable to download video data: HTTP Error 403: Forbidden\nTraceback..."
    assert short(Exception(raw)) == "unable to download video data: HTTP Error 403: Forbidden"


def test_stage_wraps():
    with pytest.raises(AppError, match="^download failed$"):
        with stage("download"):
            raise RuntimeError("boom")


def test_stage_keeps_app_errors():
    with pytest.raises(AppError, match="^playlists are not supported$"):
        with stage("probe"):
            raise AppError("playlists are not supported")


def test_as_app_error():
    assert str(as_app_error(ValueError("x"))) == "something went wrong"
