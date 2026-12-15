from telegram import CallbackQuery, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from bot import cards, jellyfin, videos, views
from bot.auth import current_user
from core import accounts
from core.errors import as_app_error
from database import db, jobs
from database.users import User


async def _job_action(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, user: User, job_id: int, action: str) -> None:
    cards.clear_edit(context)
    job = jobs.get(job_id)
    if job is None or job.user_id != user.id or not job.open:
        await query.answer(views.CLOSED)
        return
    await query.answer()
    await cards.JOB_ACTIONS[action](context.bot, user, job)


async def _edit_action(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, user: User, job_id: int, field: str) -> None:
    job = jobs.get(job_id)
    if job is None or job.user_id != user.id or not job.open:
        await query.answer(views.CLOSED)
        return
    await query.answer()
    await cards.start_edit(query.message, context, user, job, field)


async def _request(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, user: User, request_id: int, allow: bool) -> None:
    _, library, requester = accounts.decide_request(user, request_id, allow)
    await query.answer()
    await query.edit_message_text(**views.decided_text(requester.name, library.name, allow))
    await context.bot.send_message(requester.telegram_id, **views.decision_text(user.name, library.name, allow))


async def _review(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, admin: User, job_id: int, approve: bool) -> None:
    job, owner = accounts.review(admin, jobs.get(job_id), approve)
    await query.answer()
    await query.edit_message_text(**views.reviewed_text(owner.name, job.track, approve))
    if approve:
        await cards.do_save(context.bot, owner, job, reviewed=True)
    else:
        await cards.render(context.bot, job, views.REJECTED, buttons=False)


async def _pick(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, user: User, key: int, video: bool) -> None:
    pick = videos.take_pick(context, user.id, key)
    if pick is None:
        await query.answer(views.CLOSED)
        return
    await query.answer()
    url, fields = pick
    if video:
        await videos.download(context.bot, query.message, user, url)
        return
    original = query.message.reply_to_message or query.message
    await query.message.delete()
    await cards.new_card(context.bot, original, user, url, fields)


async def _video_open(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, user: User, video_id: int) -> None:
    await query.answer()
    await videos.open_card(query.message, user, video_id)


async def _video_send(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, user: User, video_id: int) -> None:
    await query.answer(views.SENDING)
    await videos.send(context.bot, query.message, user, video_id)


async def _video_delete(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, user: User, video_id: int) -> None:
    await query.answer()
    await videos.delete(query.message, user, video_id)


def _job(action: str):
    async def handler(query, context, user, item_id):
        await _job_action(query, context, user, item_id, action)

    return handler


def _edit(field: str):
    async def handler(query, context, user, item_id):
        await _edit_action(query, context, user, item_id, field)

    return handler


def _flag(handler, value: bool):
    async def wrapped(query, context, user, item_id):
        await handler(query, context, user, item_id, value)

    return wrapped


HANDLERS = {
    **{action: _job(action) for action in cards.JOB_ACTIONS},
    **{f"edit_{field}": _edit(field) for field in views.EDIT_FIELDS},
    views.ALLOW: _flag(_request, True),
    views.DENY: _flag(_request, False),
    views.APPROVE: _flag(_review, True),
    views.REJECT: _flag(_review, False),
    views.PICK_AUDIO: _flag(_pick, False),
    views.PICK_VIDEO: _flag(_pick, True),
    views.VIDEO_OPEN: _video_open,
    views.VIDEO_SEND: _video_send,
    views.VIDEO_DELETE: _video_delete,
}


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, _, item = query.data.partition(":")
    user = current_user(update)
    item_id = db.as_id(item)
    handler = HANDLERS.get(action)
    if user is None or item_id is None or handler is None:
        await query.answer(views.CLOSED)
        return
    try:
        await handler(query, context, user, item_id)
        await jellyfin.sync_if_changed(context.bot)
    except Exception as e:
        error = views.error_text(as_app_error(e))
        try:
            await query.answer(error["text"][:200], show_alert=True)
        except TelegramError:
            await query.message.reply_text(**error)
