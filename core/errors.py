import logging
import re
from contextlib import contextmanager

ANSI = re.compile(r"\x1b\[[0-9;]*m")
DETAIL_LIMIT = 120
NO_PERMISSION = "insufficient permissions"

log = logging.getLogger(__name__)


class AppError(Exception):
    pass


def short(e: BaseException) -> str:
    lines = ANSI.sub("", str(e)).replace("ERROR:", "").strip().splitlines()
    return (lines[0].strip() if lines else type(e).__name__)[:DETAIL_LIMIT]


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
        raise AppError(f"{action} failed") from e
