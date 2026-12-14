import asyncio
import logging

from telegram import Bot
from telegram.error import TelegramError

import config
from bot import views
from core import jellyfin
from database import audit

log = logging.getLogger(__name__)


async def sync(bot: Bot, *, refresh: bool = False) -> jellyfin.SyncResult | None:
    if not jellyfin.enabled():
        return None
    try:
        result = await asyncio.to_thread(jellyfin.sync, refresh)
    except Exception:
        log.exception("jellyfin sync failed")
        return None
    for user, password in result.created:
        try:
            await bot.send_message(user.telegram_id, **views.jellyfin_login(config.JELLYFIN_PUBLIC_URL, user.name, password))
        except TelegramError:
            log.warning("could not send jellyfin login to %s", user.name)
    return result


async def sync_if_changed(bot: Bot) -> None:
    if not jellyfin.enabled():
        audit.changed.clear()
        audit.take_dirty()
        return
    lib_ids, video_user_ids = audit.take_dirty()
    should_sync = audit.changed.is_set() or (
        bool(lib_ids or video_user_ids) and await asyncio.to_thread(jellyfin.needs_sync, lib_ids, video_user_ids)
    )
    if should_sync:
        audit.changed.clear()
        if await sync(bot) is None:
            audit.changed.set()
            for library_id in lib_ids:
                audit.mark_library_dirty(library_id)
            for user_id in video_user_ids:
                audit.mark_video_dirty(user_id)
            return
    if lib_ids or video_user_ids:
        await asyncio.to_thread(jellyfin.refresh, lib_ids, video_user_ids)
