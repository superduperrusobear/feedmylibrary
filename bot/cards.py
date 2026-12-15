import asyncio
import logging
from dataclasses import replace

from telegram import Bot, InputMediaPhoto, Message, Update
from telegram.constants import ChatAction
from telegram.error import BadRequest, TelegramError
from telegram.ext import ContextTypes

import config
from bot import notify, parse, views
from bot.auth import registered
from bot.videos import offer_choice
from core import accounts, metadata, pipeline
from core import videos as core_videos
from core.accounts import ReviewRequired
from core.errors import AppError, as_app_error
from database import jobs, libraries
from database.jobs import Job
from database.users import User

MAX_LINKS = 5
EDITING = "editing"

log = logging.getLogger(__name__)


async def render(bot: Bot, job: Job, status: str, extra=(), *, buttons: bool = True, art: bool = False) -> None:
    card = views.card(job.track, status, libraries.get(job.library_id).name, extra)
    target = {
        "chat_id": job.chat_id,
        "message_id": job.message_id,
        "reply_markup": views.controls(job.id) if buttons else None,
    }
    try:
        if art:
            photo = await asyncio.to_thread(pipeline.cover, job.track)
            await bot.edit_message_media(InputMediaPhoto(photo, **card), **target)
        else:
            await bot.edit_message_caption(**card, **target)
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            log.warning("card %s not updated: %s", job.id, e)


async def new_card(bot: Bot, message: Message, user: User, url: str, fields: dict[str, str]) -> Job | None:
    fields = dict(fields)
    try:
        library = accounts.writable_library(user, fields.pop("library", None))
        await message.chat.send_action(ChatAction.UPLOAD_PHOTO)
        track = await asyncio.to_thread(pipeline.prepare, url, fields)
    except Exception as e:
        await notify.report(bot, message, e)
        return None
    job = jobs.create(user.id, library.id, message.chat_id, track)
    photo = await asyncio.to_thread(pipeline.cover, track)
    sent = await message.reply_photo(photo, **views.card(track, views.READY, library.name), reply_markup=views.controls(job.id))
    jobs.set_message(job, sent.message_id)
    return job


async def do_save(bot: Bot, user: User, job: Job, reviewed: bool = False) -> None:
    if not jobs.claim_saving(job, reviewed):
        return
    await render(bot, job, views.SAVING, buttons=False)
    try:
        path = await asyncio.to_thread(accounts.save_song, user, job, reviewed)
    except ReviewRequired:
        jobs.set_status(job, jobs.REVIEW)
        await render(bot, job, views.REVIEW, buttons=False)
        await notify.review(bot, user, job)
        return
    except Exception as e:
        error = str(as_app_error(e))
        jobs.set_status(job, jobs.FAILED, error)
        await render(bot, job, views.FAILED, [("error", error)])
        return
    location = path.relative_to(config.LIBRARY_ROOT).with_suffix("").as_posix()
    await render(bot, job, views.SAVED, [("id", str(job.id)), ("path", location), ("format", path.suffix[1:])], buttons=False)


async def do_lookup(bot: Bot, user: User, job: Job) -> None:
    await render(bot, job, views.LOOKING_UP, buttons=False)
    jobs.set_track(job, await asyncio.to_thread(metadata.enrich, job.track))
    await render(bot, job, views.READY, art=True)


async def do_cancel(bot: Bot, user: User, job: Job) -> None:
    jobs.set_status(job, jobs.CANCELLED)
    await render(bot, job, views.CANCELLED, buttons=False)


async def do_set(bot: Bot, user: User, job: Job, fields: dict[str, str]) -> None:
    fields = dict(fields)
    name = fields.pop("library", None)
    if name:
        jobs.set_library(job, accounts.writable_library(user, name).id)
    jobs.set_track(job, replace(job.track, **fields))
    await render(bot, job, views.READY)


async def start_edit(message: Message, context: ContextTypes.DEFAULT_TYPE, user: User, job: Job, field: str) -> None:
    if field == "library":
        library = libraries.get(job.library_id)
        current = library.name if library else ""
        writable = [row["name"] for row in libraries.listing(user.id) if row["role"] in libraries.WRITE_ROLES]
        sent = await message.reply_text(**views.edit_prompt(field, current, writable))
    else:
        sent = await message.reply_text(**views.edit_prompt(field, getattr(job.track, field, "")))
    context.user_data[EDITING] = (job.id, field, sent.message_id)


def clear_edit(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop(EDITING, None)


JOB_ACTIONS = {"save": do_save, "lookup": do_lookup, "cancel": do_cancel}


async def own_open_job(message: Message, user: User) -> Job | None:
    reply = message.reply_to_message
    job = jobs.by_message(message.chat_id, reply.message_id) if reply else jobs.latest_open(user.id)
    if job is None or job.user_id != user.id or not job.open:
        await message.reply_text(views.NO_CARD)
        return None
    return job


@registered
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    message = update.effective_message
    links = parse.urls(message.text)
    if links:
        clear_edit(context)
        fields = parse.fields(message.text)
        if len(links) > MAX_LINKS:
            raise AppError(f"send at most {MAX_LINKS} links at a time")
        for url in links:
            if core_videos.allowed(user):
                await offer_choice(message, context, user.id, url, fields)
            else:
                await new_card(context.bot, message, user, url, fields)
        return
    pending = context.user_data.pop(EDITING, None)
    if pending is not None:
        job_id, field, prompt_id = pending
        try:
            await context.bot.delete_message(message.chat_id, prompt_id)
        except TelegramError:
            pass
        job = jobs.get(job_id)
        if job is None or job.user_id != user.id or not job.open:
            await message.reply_text(views.NO_CARD)
            return
        raw = message.text.strip()
        value = "" if raw == parse.CLEAR else raw
        if field == "library" and not value:
            raise AppError("library name cannot be empty")
        await do_set(context.bot, user, job, {field: value})
        return
    fields = parse.fields(message.text)
    if not fields:
        await message.reply_text(views.HINT)
        return
    job = await own_open_job(message, user)
    if job:
        await do_set(context.bot, user, job, fields)


@registered
async def on_save(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    clear_edit(context)
    message = update.effective_message
    links = parse.urls(message.text)
    if not links:
        job = await own_open_job(message, user)
        if job:
            await do_save(context.bot, user, job)
        return
    if len(links) > MAX_LINKS:
        raise AppError(f"send at most {MAX_LINKS} links at a time")
    fields = parse.fields(message.text)
    for url in links:
        job = await new_card(context.bot, message, user, url, fields)
        if job:
            await do_save(context.bot, user, job)


async def run_on_open_job(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User, action) -> None:
    job = await own_open_job(update.effective_message, user)
    if job:
        await action(context.bot, user, job)


@registered
async def on_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    await run_on_open_job(update, context, user, do_lookup)
