import shutil
import subprocess

import mutagen
import pytest

from core.models import Track
from core.tagger import tag

FORMATS = {
    "flac": (["-c:a", "flac"], None),
    "mp3": (["-c:a", "libmp3lame"], "APIC:Cover"),
    "m4a": (["-c:a", "aac"], "covr"),
    "opus": (["-c:a", "libopus"], "metadata_block_picture"),
}

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@pytest.mark.parametrize("fmt", sorted(FORMATS))
def test_tag_formats(tmp_path, fmt):
    codec, art_key = FORMATS[fmt]
    path = tmp_path / f"out.{fmt}"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1", *codec, str(path)],
        check=True,
    )
    track = Track(source_url="u", artist="Artist", title="Song", album="Album", genre="Rock")
    tag(path, track, b"\xff\xd8\xff\xe0fakejpeg")

    easy = mutagen.File(path, easy=True)
    assert easy["artist"] == ["Artist"]
    assert easy["title"] == ["Song"]
    assert easy["album"] == ["Album"]
    assert easy["genre"] == ["Rock"]
    raw = mutagen.File(path)
    if art_key:
        assert art_key in raw
    else:
        assert len(raw.pictures) == 1
