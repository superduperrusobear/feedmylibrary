import re

URL_RE = re.compile(r"https?://\S+")

KEYS = {
    "artist": "artist",
    "a": "artist",
    "title": "title",
    "song": "title",
    "t": "title",
    "album": "album",
    "l": "album",
    "genre": "genre",
    "g": "genre",
    "library": "library",
    "lib": "library",
    "to": "library",
}
KEY_RE = re.compile(r"(?<!\S)(" + "|".join(sorted(KEYS, key=len, reverse=True)) + r")\s*[=:]\s*", re.I)
CLEAR = "-"


def urls(text: str) -> list[str]:
    return URL_RE.findall(text)


def fields(text: str) -> dict[str, str]:
    parts = KEY_RE.split(URL_RE.sub(" ", text))
    result = {}
    for key, value in zip(parts[1::2], parts[2::2]):
        value = value.strip().strip("\"'")
        result[KEYS[key.lower()]] = "" if value == CLEAR else value
    return result
