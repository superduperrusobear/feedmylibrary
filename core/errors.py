import logging
import re
from contextlib import contextmanager

ANSI = re.compile(r"\x1b\[[0-9;]*m")
DETAIL_LIMIT = 120
NO_PERMISSION = "insufficient permissions"

YTDLP_ERRORS = (
    (("429", "too many requests", "rate limit", "rate-limit"), "rate limited, try again shortly", False),
    (("confirm your age", "age-restricted", "inappropriate for some users"), "age-restricted, requires cookies", True),
    (
        ("confirm you're not a bot", "sign in to confirm", "use --cookies", "cookies-from-browser", "login required", "authentication required"),
        "site requires login/cookies",
        True,
    ),
    (("private video", "this video is private", "members-only", "join this channel"), "video is private or members-only", True),
    (("not available in your country", "blocked it in your country", "geo-restricted", "geographically restricted"), "blocked in this server's region", True),
    (("larger than max-filesize", "max-filesize"), "exceeds size or quota limit", True),
    (("unsupported url",), "unsupported link", True),
    (("video unavailable", "has been removed", "been deleted", "does not exist", "account associated with this video"), "media is unavailable or deleted", True),
)

log = logging.getLogger(__name__)


class AppError(Exception):
    pass


def short(e: BaseException) -> str:
    lines = ANSI.sub("", str(e)).replace("ERROR:", "").strip().splitlines()
    return (lines[0].strip() if lines else type(e).__name__)[:DETAIL_LIMIT]


def _match_ytdlp(e: BaseException) -> tuple[str, bool] | None:
    text = ANSI.sub("", str(e)).lower()
    for patterns, message, permanent in YTDLP_ERRORS:
        if any(pattern in text for pattern in patterns):
            return message, permanent
    return None


def ytdlp_reason(e: BaseException) -> str | None:
    match = _match_ytdlp(e)
    return match[0] if match else None


def is_permanent_ytdlp(e: BaseException) -> bool:
    match = _match_ytdlp(e)
    return bool(match and match[1])


def as_app_error(e: BaseException) -> AppError:
    if isinstance(e, AppError):
        return e
    log.exception("unexpected error", exc_info=e)
    return AppError("something went wrong")


@contextmanager
def stage(action: str):
    try:
        yield
    except AppError:
        raise
    except Exception as e:
        log.exception("%s failed: %s", action, short(e))
        raise AppError(ytdlp_reason(e) or f"{action} failed") from e
