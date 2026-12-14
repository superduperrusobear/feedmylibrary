import io
import logging
from urllib.parse import urljoin

import requests
from PIL import Image

from core import net
from core.errors import AppError

MAX_SIZE = 1200
MAX_BYTES = 10 * 1024 * 1024
MAX_REDIRECTS = 3
PLACEHOLDER_SIZE = 600
PLACEHOLDER_COLOR = (40, 40, 40)

Image.MAX_IMAGE_PIXELS = 25_000_000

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


def _download_capped(url: str) -> bytes:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        net.require_public_url(current)
        with requests.get(current, timeout=15, stream=True, allow_redirects=False) as response:
            if response.is_redirect and "location" in response.headers:
                current = urljoin(current, response.headers["location"])
                continue
            response.raise_for_status()
            chunks = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                chunks.extend(chunk)
                if len(chunks) > MAX_BYTES:
                    raise AppError("artwork too large")
            return bytes(chunks)
    raise AppError("too many redirects")


def fetch(url: str) -> bytes | None:
    try:
        return square(_download_capped(url))
    except (requests.RequestException, OSError, AppError, Image.DecompressionBombError):
        log.warning("artwork fetch failed: %s", url, exc_info=True)
        return None
