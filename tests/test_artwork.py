import io

from PIL import Image

from core.artwork import square


def _png(width, height):
    out = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(out, "PNG")
    return out.getvalue()


def test_square_crops_widescreen():
    assert Image.open(io.BytesIO(square(_png(1280, 720)))).size == (720, 720)


def test_square_caps_size():
    assert Image.open(io.BytesIO(square(_png(3000, 3000), max_size=1000))).size == (1000, 1000)
