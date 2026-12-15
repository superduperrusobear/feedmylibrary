import pytest
import requests

from core import metadata
from core.metadata import clean, clean_album, clean_query, enrich, from_source, pick_release, score_candidate, similar
from core.models import Track


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Song (Official Video)", "Song"),
        ("Song [HQ]", "Song"),
        ("Song (Official Music Video) [4K]", "Song"),
        ("Song (Lyrics)", "Song"),
        ("Song (Prod. Pi'erre) (Explicit)", "Song"),
        ("Song | Official Audio", "Song"),
        ("Song (feat. Someone)", "Song (feat. Someone)"),
        ("Song (Remix)", "Song (Remix)"),
    ],
)
def test_clean(raw, expected):
    assert clean(raw) == expected


def test_clean_query_strips_features_and_prod():
    assert clean_query("Song (feat. Guest) (Prod. Metro)") == "Song"
    assert clean_query("Song ft. Guest") == "Song"
    assert clean_album("Pandora - Single") == "Pandora"
    assert clean_album("IDCILY - EP") == "IDCILY"


def test_split_artist_from_title():
    track = from_source({"webpage_url": "u", "title": "Artist - Song (Official Audio)", "uploader": "Label"})
    assert (track.artist, track.title) == ("Artist", "Song")


def test_split_quoted_title():
    track = from_source({"webpage_url": "u", "title": 'Benji Blue Bills "OPP" (Official Music Video)', "uploader": "WorldStarHipHop"})
    assert (track.artist, track.title) == ("Benji Blue Bills", "OPP")


def test_topic_uploader():
    track = from_source({"webpage_url": "u", "title": "Song", "uploader": "Artist - Topic"})
    assert (track.artist, track.title) == ("Artist", "Song")


def test_vevo_uploader():
    track = from_source({"webpage_url": "u", "title": "Song", "uploader": "ArtistVEVO"})
    assert track.artist == "Artist"


def test_native_music_fields_win_when_consistent_with_source():
    info = {
        "webpage_url": "u",
        "title": "Artist - Song (Official Video)",
        "track": "Song",
        "artist": "Artist",
        "album": "Album",
        "uploader": "Z",
    }
    track = from_source(info)
    assert (track.artist, track.title, track.album) == ("Artist", "Song", "Album")


def test_ignores_mismatched_content_id_sample_claim():
    info = {
        "webpage_url": "u",
        "title": "NewRapper - My Street Song (Official Video)",
        "uploader": "NewRapper",
        "track": "90s Sampled Ballad",
        "artist": "Some 90s Singer",
        "album": "90s Greatest Hits",
    }
    track = from_source(info)
    assert (track.artist, track.title, track.album) == ("NewRapper", "My Street Song", "")


def test_pick_release_prefers_official_album_over_single_and_comp():
    releases = [
        {"title": "Comp", "status": "Official", "release-group": {"primary-type": "Compilation"}},
        {"title": "Single", "status": "Official", "release-group": {"primary-type": "Single"}},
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
        ("OPP", "Opposite", False),
        ("Jump", "Jump Around", False),
        ("Future", "Back To The Future Orchestra", False),
        ("Robert Gang", "Something Else", False),
        ("", "x", False),
    ],
)
def test_similar(a, b, expected):
    assert similar(a, b) is expected


def test_never_matches_unrelated_90s_artist_with_same_title(monkeypatch):
    def fake_search(term):
        return [
            {
                "trackName": "Crazy",
                "artistName": "Seal",
                "collectionName": "Seal (1991)",
                "primaryGenreName": "Pop",
                "artworkUrl100": "https://img/90s.jpg",
                "trackTimeMillis": 270000,
            },
            {
                "trackName": "O.P.P.",
                "artistName": "Naughty By Nature",
                "collectionName": "Naughty By Nature",
                "primaryGenreName": "Hip-Hop/Rap",
                "artworkUrl100": "https://img/91.jpg",
                "trackTimeMillis": 269000,
            },
        ]

    monkeypatch.setattr(metadata, "_itunes_search", fake_search)
    # Underground artist not on iTunes with common title "Crazy" -> must NOT match Seal!
    assert metadata.itunes(Track(source_url="u", title="Crazy", artist="TheUndergroundKid", duration=140)) is None
    # Reupload channel with "Benji Blue Bills OPP" -> must NOT match Naughty By Nature!
    assert metadata.itunes(Track(source_url="u", title="Benji Blue Bills OPP", artist="WorldStarHipHop", duration=140)) is None


def test_scoring_prefers_studio_and_matching_duration_over_karaoke():
    track = Track(source_url="u", title="OPP", artist="Benji Blue Bills", duration=150)
    studio = score_candidate(track, "OPP", "Benji Blue Bills", "Real Album", 148)
    karaoke = score_candidate(track, "OPP (Karaoke Version)", "Benji Blue Bills", "Karaoke Hits", 148)
    wrong_word = score_candidate(track, "Opposite", "Benji Blue Bills", "Album", 148)
    long_loop = score_candidate(track, "OPP", "Benji Blue Bills", "Album", 3600)
    assert studio >= 0.84
    assert karaoke == 0.0 and long_loop == 0.0 and wrong_word == 0.0


def test_itunes_picks_best_candidate_and_recovers_embedded_title(monkeypatch):
    def fake_search(term):
        if "WorldStar" in term:
            return []
        return [
            {"trackName": "O.P.P.", "artistName": "Naughty By Nature", "collectionName": "1991", "trackTimeMillis": 269000},
            {"trackName": "OPP (Karaoke)", "artistName": "Karaoke Kings", "collectionName": "Hits", "trackTimeMillis": 150000},
            {
                "trackName": "OPP",
                "artistName": "Benji Blue Bills",
                "collectionName": "OPP - Single",
                "primaryGenreName": "Hip-Hop/Rap",
                "artworkUrl100": "https://img/100x100bb.jpg",
                "trackTimeMillis": 152000,
            },
        ]

    monkeypatch.setattr(metadata, "_itunes_search", fake_search)
    track = Track(source_url="u", title="OPP", artist="Benji Blue Bills", duration=150)
    hit = metadata.itunes(track)
    assert hit["album"] == "OPP" and hit["genre"] == "Hip-Hop/Rap" and "1200x1200bb" in hit["art_url"]

    reupload = Track(source_url="u", title="Benji Blue Bills OPP", artist="WorldStar", duration=150)
    hit2 = metadata.itunes(reupload)
    assert hit2 is not None and hit2["artist"] == "Benji Blue Bills"


def test_deezer_lookup(monkeypatch):
    monkeypatch.setattr(
        metadata,
        "_deezer_search",
        lambda q: [
            {
                "title": "Pandora",
                "duration": 210,
                "artist": {"name": "Wisp"},
                "album": {"id": 42, "title": "Pandora - EP", "cover_xl": "https://cdn/1000.jpg"},
            }
        ],
    )
    monkeypatch.setattr(metadata, "_deezer_genre", lambda aid: "Alternative" if aid == 42 else "")
    hit = metadata.deezer(Track(source_url="u", title="Pandora", artist="Wisp", duration=212))
    assert hit == {"title": "Pandora", "artist": "Wisp", "album": "Pandora", "genre": "Alternative", "art_url": "https://cdn/1000.jpg"}


def _provider(result, calls=None):
    def provider(track):
        if calls is not None:
            calls.append(track.title)
        if isinstance(result, Exception):
            raise result
        return dict(result) if result else None

    return provider


FULL = {"title": "Song", "artist": "Artist", "album": "Album", "genre": "Rap", "art_url": "itunes"}
PARTIAL = {"title": "Song", "artist": "Artist", "album": "Album", "genre": "", "art_url": "caa"}
FALLBACK = {"title": "Song", "artist": "Artist", "album": "Other", "genre": "Rap", "art_url": "deezer"}


def test_enrich_stops_early_when_complete(monkeypatch):
    second_calls = []
    monkeypatch.setattr(metadata, "PROVIDERS", {"iTunes": _provider(FULL), "Deezer": _provider(FALLBACK, second_calls)})
    track = enrich(Track(source_url="u", title="song", artist="artist"))
    assert track.lookup == "iTunes" and second_calls == []


def test_enrich_merges_blanks(monkeypatch):
    monkeypatch.setattr(metadata, "PROVIDERS", {"iTunes": _provider(PARTIAL), "Deezer": _provider(FALLBACK)})
    track = enrich(Track(source_url="u", title="song", artist="artist"))
    assert (track.album, track.genre, track.art_url) == ("Album", "Rap", "caa")
    assert track.lookup == "iTunes"


def test_enrich_falls_back(monkeypatch):
    monkeypatch.setattr(metadata, "PROVIDERS", {"iTunes": _provider(requests.HTTPError("503")), "Deezer": _provider(FALLBACK)})
    track = enrich(Track(source_url="u", title="song", artist="artist"))
    assert (track.album, track.art_url, track.lookup) == ("Other", "deezer", "Deezer")


def test_enrich_no_match(monkeypatch):
    monkeypatch.setattr(metadata, "PROVIDERS", {"iTunes": _provider(None), "Deezer": _provider(None)})
    track = enrich(Track(source_url="u", title="song", artist="artist"))
    assert (track.title, track.lookup) == ("song", "No match")
