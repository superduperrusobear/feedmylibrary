import shutil
import subprocess

import mutagen
import pytest

from core.downloader import CODECS, transcode
from core.models import Track
from core.tagger import tag

ART_KEYS = {"mp3": "APIC:Cover", "m4a": "covr", "opus": "metadata_block_picture"}

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@pytest.fixture
def wav(tmp_path):
    path = tmp_path / "src.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1", str(path)],
        check=True,
    )
    return path


@pytest.mark.parametrize("fmt", sorted(CODECS))
def test_transcode_and_tag(tmp_path, wav, fmt):
    path = transcode(wav, fmt, tmp_path / f"out.{fmt}")
    track = Track(source_url="u", artist="Artist", title="Song", album="Album", genre="Rock")
    tag(path, track, b"\xff\xd8\xff\xe0fakejpeg")

    easy = mutagen.File(path, easy=True)
    assert easy["artist"] == ["Artist"]
    assert easy["title"] == ["Song"]
    assert easy["album"] == ["Album"]
    assert easy["genre"] == ["Rock"]
    assert ART_KEYS[fmt] in mutagen.File(path)
