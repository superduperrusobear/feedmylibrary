import pytest

from core.models import Track
from core.storage import commit, human_size, parse_size, remove, safe, staging, target


@pytest.mark.parametrize("text, expected", [("500M", 500 * 1024**2), ("5g", 5 * 1024**3), ("1.5GB", int(1.5 * 1024**3)), ("100", 100), ("x", None)])
def test_parse_size(text, expected):
    assert parse_size(text) == expected


def test_human_size():
    assert (human_size(512), human_size(1536), human_size(5 * 1024**3)) == ("512B", "1.5K", "5.0G")


def test_remove_prunes_empty_dirs(tmp_path):
    song = tmp_path / "lib" / "Artist" / "Album" / "Song.opus"
    song.parent.mkdir(parents=True)
    song.write_bytes(b"x")
    remove(song)
    assert not (tmp_path / "lib" / "Artist").exists()
    assert (tmp_path / "lib").exists()


def test_safe_replaces_unsafe_chars():
    assert safe('AC/DC: "Live"?', "x") == "AC_DC_ _Live__"


def test_safe_fallback():
    assert safe("  ..  ", "Fallback") == "Fallback"


def test_target_layout(tmp_path):
    track = Track(source_url="u", artist="Artist", album="Album", title="Song")
    assert target(tmp_path, track, ".opus") == tmp_path / "Artist" / "Album" / "Song.opus"


def test_target_fallbacks(tmp_path):
    assert target(tmp_path, Track(source_url="u"), ".m4a") == tmp_path / "Unknown Artist" / "Singles" / "Untitled.m4a"


def test_staging_and_commit(tmp_path):
    stage = staging(tmp_path)
    assert (stage / ".ndignore").exists()
    src = stage / "file.opus"
    src.write_bytes(b"data")
    dest = commit(src, tmp_path / "A" / "B" / "song.opus")
    assert dest.read_bytes() == b"data"
    assert not src.exists()

    second = stage / "file2.opus"
    second.write_bytes(b"other")
    dest2 = commit(second, tmp_path / "A" / "B" / "song.opus")
    assert dest2.name == "song (2).opus"
    assert dest.read_bytes() == b"data" and dest2.read_bytes() == b"other"
