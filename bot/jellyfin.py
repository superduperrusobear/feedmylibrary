import asyncio
import logging

from telegram import Bot, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

import config
from bot import views
from core import jellyfin
from core.errors import AppError
from database import audit, users
from database.users import User

ADMIN_WORDS = ("sync", "accounts", "link", "unlink")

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
    if word in ADMIN_WORDS and not user.admin:
        raise AppError("usage: /jf, or /jf reset")
    if word == "sync":
        result = await sync(context.bot)
        if result is None:
            raise AppError("jellyfin sync failed, see the log")
        await update.effective_message.reply_text(**views.jellyfin_synced(result))
        return
    if word == "accounts":
        rows = await asyncio.to_thread(jellyfin.accounts)
        await update.effective_message.reply_text(**views.jellyfin_accounts(rows))
        return
    if word == "link":
        if len(context.args) != 3:
            raise AppError("usage: /jf link <bot user id> <jellyfin user id>")
        account = await asyncio.to_thread(jellyfin.link, user, users.find(context.args[1]), context.args[2])
        await update.effective_message.reply_text(**views.done(f"linked {context.args[1]} to jellyfin {account['Name']}, its access is now managed"))
        await sync(context.bot)
        return
    if word == "unlink":
        if len(context.args) != 2:
            raise AppError("usage: /jf unlink <bot user id>")
        jellyfin.unlink(user, users.find(context.args[1]))
        await update.effective_message.reply_text(**views.done(f"unlinked {context.args[1]}, the jellyfin account is left as it is"))
        return
    await update.effective_message.reply_text(**views.jellyfin_info(config.JELLYFIN_PUBLIC_URL, user.name))
