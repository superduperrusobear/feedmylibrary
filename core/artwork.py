import io
import logging

import requests
from PIL import Image

MAX_SIZE = 1200
PLACEHOLDER_SIZE = 600
PLACEHOLDER_COLOR = (40, 40, 40)

log = logging.getLogger(__name__)


def _jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=95)
    return out.getvalue()


def placeholder() -> bytes:
    return _jpeg(Image.new("RGB", (PLACEHOLDER_SIZE, PLACEHOLDER_SIZE), PLACEHOLDER_COLOR))


def square(data: bytes, max_size: int = MAX_SIZE) -> bytes:
    image = Image.open(io.BytesIO(data)).convert("RGB")
    side = min(image.size)
    left = (image.width - side) // 2
    top = (image.height - side) // 2
    image = image.crop((left, top, left + side, top + side))
    if side > max_size:
        image = image.resize((max_size, max_size), Image.LANCZOS)
    return _jpeg(image)


def fetch(url: str) -> bytes | None:
    try:
        response = requests.get(url, timeout=15)
        response.raise_for_status()
        return square(response.content)
    except (requests.RequestException, OSError):
        log.warning("artwork fetch failed: %s", url, exc_info=True)
        return None
