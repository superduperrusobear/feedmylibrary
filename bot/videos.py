import asyncio
import time
from pathlib import Path

from telegram import Bot, Message, Update
from telegram.ext import ContextTypes

from bot import views
from bot.auth import registered
from core import storage
from core import videos as core_videos
from core.errors import AppError, as_app_error
from database import videos
from database.users import User

PICKS = "picks"
NEXT_PICK = "next_pick"
PICK_TTL = 3600
SEND_TIMEOUT = 600
UPLOAD_LIMIT = 50 * 1024 * 1024


def _prune_picks(picks: dict, now: float) -> None:
    expired = [key for key, (_, _, _, created) in picks.items() if now - created > PICK_TTL]
    for key in expired:
        picks.pop(key, None)


async def offer_choice(message: Message, context: ContextTypes.DEFAULT_TYPE, user_id: int, url: str, fields: dict[str, str]) -> None:
    now = time.monotonic()
    picks = context.bot_data.setdefault(PICKS, {})
    _prune_picks(picks, now)
    key = context.bot_data.get(NEXT_PICK, 0) + 1
    context.bot_data[NEXT_PICK] = key
    picks[key] = (user_id, url, fields, now)
    await message.reply_text(views.PICK, reply_markup=views.pick_controls(key))


def take_pick(context: ContextTypes.DEFAULT_TYPE, user_id: int, key: int) -> tuple[str, dict[str, str]] | None:
    picks = context.bot_data.get(PICKS, {})
    entry = picks.get(key)
    if entry is None:
        return None
    owner_id, url, fields, created = entry
    if time.monotonic() - created > PICK_TTL:
        picks.pop(key, None)
        return None
    if owner_id != user_id:
        return None
    picks.pop(key, None)
    return url, fields


async def send_file(bot: Bot, chat_id: int, path: Path, title: str) -> None:
    if path.stat().st_size > UPLOAD_LIMIT:
        raise AppError(f"too large for telegram, max {storage.human_size(UPLOAD_LIMIT)}")
    with path.open("rb") as file:
        await bot.send_video(
            chat_id,
            file,
            caption=title,
            supports_streaming=True,
            read_timeout=SEND_TIMEOUT,
            write_timeout=SEND_TIMEOUT,
        )


async def download(bot: Bot, message: Message, user: User, url: str) -> None:
    await message.edit_text(views.VIDEO_DOWNLOADING)
    try:
        fetched = await asyncio.to_thread(core_videos.fetch, user, url)
        if fetched.video is not None:
            await message.edit_text(**views.video_card(fetched.video), reply_markup=views.video_controls(fetched.video.id))
            return
        try:
            await send_file(bot, message.chat_id, fetched.path, fetched.title)
        finally:
            fetched.path.unlink(missing_ok=True)
    except Exception as e:
        await message.edit_text(**views.error_text(as_app_error(e)))
        return
    await message.edit_text(views.VIDEO_NOT_KEPT)


async def open_card(message: Message, user: User, video_id: int) -> None:
    video = core_videos.owned(user, video_id)
    await message.reply_text(**views.video_card(video), reply_markup=views.video_controls(video.id))


async def send(bot: Bot, message: Message, user: User, video_id: int) -> None:
    video = core_videos.owned(user, video_id)
    await send_file(bot, message.chat_id, Path(video.path), video.title)


async def delete(message: Message, user: User, video_id: int) -> None:
    video = core_videos.delete(user, video_id)
    await message.edit_text(views.video_deleted(video))


@registered
async def on_videos(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    if not core_videos.allowed(user):
        raise AppError("video is not enabled for you")
    stored = videos.stored_for(user.id)
    await update.effective_message.reply_text(**views.videos_list(stored), reply_markup=views.videos_buttons(stored))
