from bot.parse import fields, urls

URL = "https://www.youtube.com/watch?v=vnMF14853kA&t=30"


def test_urls():
    assert urls(f"{URL} artist=X") == [URL]
    assert urls("https://soundcloud.com/a/b and https://youtu.be/xyz") == ["https://soundcloud.com/a/b", "https://youtu.be/xyz"]


def test_fields_unquoted_multiword():
    assert fields(f"{URL} artist=Ola Runt album=IDCILY") == {"artist": "Ola Runt", "album": "IDCILY"}


def test_fields_aliases_and_colon():
    assert fields("a: Ola Runt t=Robert Gang l=IDCILY g=Hip-Hop") == {
        "artist": "Ola Runt",
        "title": "Robert Gang",
        "album": "IDCILY",
        "genre": "Hip-Hop",
    }


def test_fields_quotes_and_clear():
    assert fields('/save title="A=B Song" genre=-') == {"title": "A=B Song", "genre": ""}


def test_fields_ignores_url_params():
    assert fields(URL) == {}


def test_fields_library():
    assert fields(f"{URL} lib=shared a=X") == {"library": "shared", "artist": "X"}


def test_fields_none():
    assert fields("hello there") == {}


def test_any_site():
    assert urls("https://vimeo.com/123 and https://x.com/a/status/1 t=Song") == ["https://vimeo.com/123", "https://x.com/a/status/1"]
    assert fields("https://vimeo.com/123 t=Song") == {"title": "Song"}
