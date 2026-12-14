from functools import wraps

from telegram import Update
from telegram import User as TelegramUser

import config
from bot import jellyfin, notify, views
from core import accounts
from core.errors import NO_PERMISSION
from database import users
from database.users import User


def display_name(tg: TelegramUser) -> str:
    return tg.username or tg.first_name or f"user{tg.id}"


def current_user(update: Update) -> User | None:
    tg = update.effective_user
    if tg.id == config.ADMIN_TELEGRAM_ID:
        return accounts.bootstrap_admin(tg.id, display_name(tg))
    user = users.by_telegram(tg.id)
    return user if user and user.active else None


def requires(admin: bool = False):
    def wrap(handler):
        @wraps(handler)
        async def wrapped(update, context):
            message = update.effective_message
            user = current_user(update)
            if user is None:
                await message.reply_text(**views.help_text(None, update.effective_user.id))
                return
            if admin and not user.admin:
                await message.reply_text(**views.error_text(NO_PERMISSION))
                return
            try:
                await handler(update, context, user)
            except Exception as e:
                await notify.report(context.bot, message, e)
            finally:
                await jellyfin.sync_if_changed(context.bot)

        return wrapped

    return wrap


registered = requires()
admin_only = requires(admin=True)
