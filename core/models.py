from dataclasses import dataclass


@dataclass
class Track:
    source_url: str
    title: str = ""
    artist: str = ""
    album: str = ""
    genre: str = ""
    art_url: str = ""
    lookup: str = ""
    duration: int = 0
    size: int = 0
