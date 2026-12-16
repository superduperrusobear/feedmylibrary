import asyncio
import logging

from pathlib import Path

from telegram import Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

import config
from bot import jellyfin, notify, views
from bot.auth import admin_only, current_user, display_name, registered
from bot.cards import clear_edit, do_cancel, render, run_on_open_job
from core import accounts, cookies, layout, storage
from core import jellyfin as core_jellyfin
from core import videos as core_videos
from core.errors import NO_PERMISSION, AppError
from database import audit, db, jobs, libraries, stats, users
from database.users import BASIC, User

SONG_LIMIT = 20
LOG_LIMIT = 25
NEGATE = "no"
OFF_WORDS = ("no", "none", "off")
PASS_WORDS = ("pass", "password")

log = logging.getLogger(__name__)


async def _reply(update: Update, payload: dict) -> None:
    await update.effective_message.reply_text(**payload)


async def _delete_and_send(update: Update, payload: dict) -> None:
    message = update.effective_message
    try:
        await message.delete()
    except (TelegramError, AttributeError):
        pass
    if getattr(message, "chat", None):
        await message.chat.send_message(**payload)
    else:
        await message.reply_text(**payload)


def _jellyfin_url() -> str:
    return config.JELLYFIN_PUBLIC_URL if core_jellyfin.enabled() else ""


def _split(args: list[str]) -> tuple[bool, str, list[str]]:
    negate = bool(args) and args[0].lower() == NEGATE
    rest = args[1:] if negate else args
    return negate, rest[0].lower() if rest else "", rest[1:]


def _visibility(public: bool) -> str:
    return "public" if public else "private"


async def on_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _reply(update, views.help_text(current_user(update), update.effective_user.id))


async def on_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tg = update.effective_user
    if not context.args:
        user = current_user(update)
        await _reply(update, views.welcome(user) if user else views.help_text(None, tg.id))
        return
    try:
        user = accounts.join(context.args[0], tg.id, display_name(tg))
    except Exception as e:
        await notify.report(context.bot, update.effective_message, e)
        return
    await _reply(update, views.welcome(user))
    await jellyfin.sync_if_changed(context.bot)


@registered
async def on_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    clear_edit(context)
    await run_on_open_job(update, context, user, do_cancel)


@registered
async def on_delete(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    message, args = update.effective_message, context.args
    if args:
        job_id = db.as_id(args[0])
        job = jobs.get(job_id) if job_id else None
    elif message.reply_to_message:
        job = jobs.by_message(message.chat_id, message.reply_to_message.message_id)
    else:
        raise AppError("usage: /d <id>, or reply /d to a saved card")
    accounts.delete_song(user, job)
    if job.message_id:
        await render(context.bot, job, views.DELETED, buttons=False)
    await _reply(update, views.done(f"deleted {accounts.describe(job)}"))


@registered
async def on_server(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    await _reply(update, views.server_text(stats.server(), accounts.max_size(), core_videos.default_lease(), core_jellyfin.enabled()))


@registered
async def on_ls(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    if not context.args:
        await _reply(update, views.songs_text(jobs.songs(libraries.member_ids(user.id), SONG_LIMIT)))
        return
    library = accounts.visible_library(user, context.args[0])
    await _reply(update, views.songs_text(jobs.songs([library.id], SONG_LIMIT)))


def _lib_new(user: User, name: str, negate: bool, params: list[str]) -> str:
    library = accounts.create_library(user, name, params[0].lower() if params else "private")
    return f"created {library.name}, {_visibility(library.public)}"


def _lib_delete(user: User, name: str, negate: bool, params: list[str]) -> str:
    library, count = accounts.delete_library(user, name)
    return f"{'emptied' if library.is_default else 'deleted'} {library.name}, {count} songs removed"


def _lib_visibility(word: str):
    def handler(user: User, name: str, negate: bool, params: list[str]) -> str:
        library = accounts.set_visibility(user, name, word)
        return f"{library.name} is {_visibility(library.public)}"

    return handler


def _lib_sub(user: User, name: str, negate: bool, params: list[str]) -> str:
    if negate:
        return f"unsubscribed from {accounts.unsubscribe(user, name).name}"
    return f"subscribed to {accounts.subscribe(user, name).name}"


def _lib_kick(user: User, name: str, negate: bool, params: list[str]) -> str:
    if not params:
        raise AppError("usage: /lib <name> kick <id>")
    target = users.find(params[0])
    library = accounts.kick(user, name, target)
    return f"{target.name} can no longer push to {library.name}, still listening"


def _lib_remove(user: User, name: str, negate: bool, params: list[str]) -> str:
    if not params:
        raise AppError("usage: /lib <name> remove <id>")
    target = users.find(params[0])
    library = accounts.remove_member(user, name, target)
    return f"removed {target.name} from {library.name}"


LIB_VERBS = {
    "new": _lib_new,
    "create": _lib_new,
    "delete": _lib_delete,
    "public": _lib_visibility("public"),
    "private": _lib_visibility("private"),
    "sub": _lib_sub,
    "kick": _lib_kick,
    "remove": _lib_remove,
}
LIB_NEGATABLE = ("sub",)
USER_NEGATABLE = ("halt", "quota", "limit", "a", "audio", "v", "video")


@registered
async def on_lib(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    args = context.args
    if not args:
        await _reply(update, views.libraries_text(libraries.listing(user.id)))
        return
    name = args[0]
    negate, verb, params = _split(args[1:])
    if not verb:
        library, rows = accounts.members(user, name)
        await _reply(update, views.members_text(library, rows))
        return
    if verb not in LIB_VERBS or (negate and verb not in LIB_NEGATABLE):
        raise AppError("usage: /lib <name> new, delete, public, private, sub, no sub, kick <id>, remove <id>")
    await _reply(update, views.done(LIB_VERBS[verb](user, name, negate, params)))


@admin_only
async def on_invite(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    args = context.args
    role = args[0].lower() if args else BASIC
    days = db.as_id(args[1]) if len(args) > 1 else accounts.DEFAULT_INVITE_DAYS
    token, _ = accounts.create_invite(user, role, days or 0)
    await _reply(update, views.invite_text(context.bot.username, token))


def _user_halt(admin: User, target: User, negate: bool, params: list[str]) -> None:
    if negate:
        accounts.resume(admin, target)
    else:
        accounts.halt(admin, target, "".join(params) or None)


def _user_quota(admin: User, target: User, negate: bool, params: list[str]) -> None:
    accounts.set_quota(admin, target, None if negate else " ".join(params))


def _user_limit(admin: User, target: User, negate: bool, params: list[str]) -> None:
    accounts.set_limit(admin, target, None if negate else " ".join(params))


def _user_role(word: str):
    def handler(admin: User, target: User, negate: bool, params: list[str]) -> None:
        accounts.set_role(admin, target, word)

    return handler


USER_VERBS = {
    "halt": _user_halt,
    "quota": _user_quota,
    "limit": _user_limit,
    "basic": _user_role("basic"),
    "priv": _user_role("priv"),
    "privileged": _user_role("priv"),
    "a": accounts.set_audio,
    "audio": accounts.set_audio,
    "v": core_videos.set_access,
    "video": core_videos.set_access,
}
USER_USAGE = "usage: /u <id> halt, quota 500M, limit 15 1d, a 50M, a quota 500M, v, v 50M, v quota 500M, v lease 15d, basic, priv, reset, purge"


@registered
async def on_user(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    args = context.args
    first = args[0].lower() if args else ""
    if not args:
        if user.admin:
            await _reply(update, views.users_text(jobs.stats()))
        else:
            await _reply(update, views.user_text(jobs.stats(user.id)[0], _jellyfin_url()))
        return
    if first == "me":
        await _reply(update, views.user_text(jobs.stats(user.id)[0], _jellyfin_url()))
        return
    if first in PASS_WORDS:
        new_password = " ".join(args[1:]).strip()
        if not new_password:
            raise AppError("usage: /u pass <new password>")
        try:
            await asyncio.to_thread(core_jellyfin.set_password, user, new_password)
            payload = views.done("✅ jellyfin password updated")
        except AppError as e:
            payload = views.error_text(e)
        await _delete_and_send(update, payload)
        return
    if first == "reset":
        secret = await asyncio.to_thread(core_jellyfin.reset_password, user)
        await _reply(update, views.jellyfin_login(config.JELLYFIN_PUBLIC_URL, user.name, secret))
        return
    if not user.admin:
        raise AppError(NO_PERMISSION)
    if first == "sync":
        if not core_jellyfin.enabled():
            raise AppError("jellyfin is not configured")
        audit.changed.clear()
        audit.take_dirty()
        result = await jellyfin.sync(context.bot, refresh=True)
        if result is None:
            raise AppError("jellyfin sync failed, see the log")
        await _reply(update, views.jellyfin_synced(result))
        return
    target = users.find(args[0])
    if target is None:
        raise AppError(f"user not found: {args[0]}")
    negate, verb, params = _split(args[1:])
    if verb == "purge" and not negate:
        count = accounts.purge(user, target)
        await _reply(update, views.done(f"purged {target.name}, {count} songs removed"))
        return
    if verb == "reset" and not negate:
        secret = await asyncio.to_thread(core_jellyfin.reset_password, target)
        await _reply(update, views.jellyfin_login(config.JELLYFIN_PUBLIC_URL, target.name, secret))
        return
    if verb:
        if verb not in USER_VERBS or (negate and verb not in USER_NEGATABLE):
            raise AppError(USER_USAGE)
        USER_VERBS[verb](user, target, negate, params)
    await _reply(update, views.user_text(jobs.stats(target.id)[0], _jellyfin_url()))


@admin_only
async def on_max(update: Update, context: ContextTypes.DEFAULT_TYPE, admin: User) -> None:
    args = context.args
    if args:
        accounts.set_max_size(admin, None if args[0].lower() in OFF_WORDS else " ".join(args))
    size = accounts.max_size()
    await _reply(update, views.done(f"max {storage.human_size(size)}, larger downloads need review" if size else "max none"))


@admin_only
async def on_lease(update: Update, context: ContextTypes.DEFAULT_TYPE, admin: User) -> None:
    args = context.args
    if args:
        core_videos.set_default_lease(admin, None if args[0].lower() in OFF_WORDS else args[0])
    lease = core_videos.default_lease()
    text = f"default video lease {core_videos.lease_label(lease)}" if lease else "default video lease disabled, videos are sent and not kept"
    await _reply(update, views.done(text))


@admin_only
async def on_pm(update: Update, context: ContextTypes.DEFAULT_TYPE, admin: User) -> None:
    message = update.effective_message
    text = (message.text or message.caption or "").partition(" ")[2].strip()
    photo = message.photo[-1].file_id if message.photo else None
    if not text and not photo:
        raise AppError("usage: /pm <message>, or a photo with /pm as caption")
    sent = 0
    for user in users.active():
        if user.id == admin.id:
            continue
        try:
            if photo:
                await context.bot.send_photo(user.telegram_id, photo, caption=text or None)
            else:
                await context.bot.send_message(user.telegram_id, text)
            sent += 1
        except TelegramError as e:
            log.warning("pm to %s failed: %s", user.name, e)
    await _reply(update, views.done(f"sent to {sent} users"))


@admin_only
async def on_paths(update: Update, context: ContextTypes.DEFAULT_TYPE, admin: User) -> None:
    await _reply(update, views.paths_text(layout.mapping(), layout.problems()))


@admin_only
async def on_cookies(update: Update, context: ContextTypes.DEFAULT_TYPE, admin: User) -> None:
    message = update.effective_message
    args = list(context.args) if context.args is not None else (message.text or message.caption or "").split()[1:]
    reply = getattr(message, "reply_to_message", None)
    doc_msg = message if getattr(message, "document", None) else (reply if reply and getattr(reply, "document", None) else None)
    if doc_msg is not None:
        doc = doc_msg.document
        try:
            if doc.file_size and doc.file_size > cookies.MAX_BYTES:
                raise AppError("cookies file is too large (max 1M)")
            tg_file = await doc.get_file()
            data = bytes(await tg_file.download_as_bytearray())
            raw_name = args[0] if args else (Path(doc.file_name).stem if doc.file_name else "default")
            saved_name, count = await asyncio.to_thread(cookies.save_source, raw_name, data)
            audit.log(admin.id, audit.COOKIES, f"{saved_name} ({count})")
            payload = views.done(f"✅ saved cookies {saved_name} ({count} entries)")
        except AppError as e:
            payload = views.error_text(e)
        if doc_msg is not message:
            try:
                await doc_msg.delete()
            except (TelegramError, AttributeError):
                pass
        await _delete_and_send(update, payload)
        return
    if not args:
        await _reply(update, views.cookies_text(cookies.list_sources()))
        return
    if args[0].lower() in OFF_WORDS:
        target_name = args[1] if len(args) > 1 else None
        removed = cookies.remove_source(target_name)
        audit.log(admin.id, audit.COOKIES, f"removed {target_name or 'all'}")
        await _reply(update, views.done(f"removed {removed} cookie files" if not target_name else f"removed cookies {target_name}"))
        return
    raise AppError("attach a Netscape cookies.txt file with caption /cookies [site], or /cookies no [site]")


@admin_only
async def on_log(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    target = users.find(context.args[0]) if context.args else None
    if context.args and target is None:
        raise AppError(f"user not found: {context.args[0]}")
    await _reply(update, views.log_text(audit.recent(LOG_LIMIT, target.id if target else None)))
