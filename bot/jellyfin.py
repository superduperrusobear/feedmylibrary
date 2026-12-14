import asyncio
import logging

from telegram import Bot, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

import config
from bot import views
from core import jellyfin
from core.errors import AppError
from database import audit
from database.users import User

log = logging.getLogger(__name__)


async def sync(bot: Bot) -> jellyfin.SyncResult | None:
    if not jellyfin.enabled():
        return None
    try:
        result = await asyncio.to_thread(jellyfin.sync)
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
    if audit.changed.is_set():
        audit.changed.clear()
        await sync(bot)


async def on_jellyfin(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    if not jellyfin.enabled():
        raise AppError("jellyfin is not configured")
    word = context.args[0].lower() if context.args else ""
    if word == "reset":
        if user.admin:
            raise AppError("the admin manages their own jellyfin login")
        secret = await asyncio.to_thread(jellyfin.reset_password, user)
        await update.effective_message.reply_text(**views.jellyfin_login(config.JELLYFIN_PUBLIC_URL, user.name, secret))
        return
    if word == "sync":
        if not user.admin:
            raise AppError("usage: /jf, or /jf reset")
        result = await sync(context.bot)
        if result is None:
            raise AppError("jellyfin sync failed, see the log")
        await update.effective_message.reply_text(**views.jellyfin_synced(result))
        return
    await update.effective_message.reply_text(**views.jellyfin_info(config.JELLYFIN_PUBLIC_URL, user.name))
