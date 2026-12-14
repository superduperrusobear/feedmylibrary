import pytest
import requests

from core import metadata
from core.metadata import clean, enrich, from_source, pick_release, similar
from core.models import Track


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Song (Official Video)", "Song"),
        ("Song [HQ]", "Song"),
        ("Song (Official Music Video) [4K]", "Song"),
        ("Song (Lyrics)", "Song"),
        ("Song (feat. Someone)", "Song (feat. Someone)"),
        ("Song (Remix)", "Song (Remix)"),
    ],
)
def test_clean(raw, expected):
    assert clean(raw) == expected


def test_split_artist_from_title():
    track = from_source({"webpage_url": "u", "title": "Artist - Song (Official Audio)", "uploader": "Label"})
    assert (track.artist, track.title) == ("Artist", "Song")


def test_topic_uploader():
    track = from_source({"webpage_url": "u", "title": "Song", "uploader": "Artist - Topic"})
    assert (track.artist, track.title) == ("Artist", "Song")


def test_vevo_uploader():
    track = from_source({"webpage_url": "u", "title": "Song", "uploader": "ArtistVEVO"})
    assert track.artist == "Artist"


def test_native_music_fields_win():
    info = {"webpage_url": "u", "title": "X - Y", "track": "Song", "artist": "Artist", "album": "Album", "uploader": "Z"}
    track = from_source(info)
    assert (track.artist, track.title, track.album) == ("Artist", "Song", "Album")


def test_pick_release_prefers_official_album():
    releases = [
        {"title": "Comp", "status": "Official", "release-group": {"primary-type": "Compilation"}},
        {"title": "Real", "status": "Official", "release-group": {"primary-type": "Album"}},
    ]
    assert pick_release(releases)["title"] == "Real"


def test_pick_release_fallbacks():
    assert pick_release([]) == {}
    assert pick_release([{"title": "Only"}])["title"] == "Only"


@pytest.mark.parametrize(
    "a, b, expected",
    [
        ("Robert Gang", "robert gang", True),
        ("Robert Gang", "Robert Gang (feat. X)", True),
        ("Ola Runt", "Ola Runt & Friend", True),
        ("Robert Gang", "Something Else", False),
        ("", "x", False),
    ],
)
def test_similar(a, b, expected):
    assert similar(a, b) is expected


def _provider(result):
    def provider(track):
        if isinstance(result, Exception):
            raise result
        return dict(result) if result else None

    return provider


MB = {"title": "Song", "artist": "Artist", "album": "Album", "genre": "", "art_url": "caa"}
IT = {"title": "Song", "artist": "Artist", "album": "Other", "genre": "Rap", "art_url": "itunes"}


def _enrich(monkeypatch, mb, it):
    monkeypatch.setattr(metadata, "PROVIDERS", {"MusicBrainz": _provider(mb), "iTunes": _provider(it)})
    return enrich(Track(source_url="u", title="song", artist="artist"))


def test_enrich_merges_blanks(monkeypatch):
    track = _enrich(monkeypatch, MB, IT)
    assert (track.album, track.genre, track.art_url) == ("Album", "Rap", "caa")
    assert track.lookup == "MusicBrainz"


def test_enrich_falls_back(monkeypatch):
    track = _enrich(monkeypatch, requests.HTTPError("503"), IT)
    assert (track.album, track.art_url, track.lookup) == ("Other", "itunes", "iTunes")


def test_enrich_no_match(monkeypatch):
    track = _enrich(monkeypatch, None, None)
    assert (track.title, track.lookup) == ("song", "No match")
