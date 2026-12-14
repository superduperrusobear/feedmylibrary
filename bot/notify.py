from telegram import Bot, Message

import config
from bot import views
from core.accounts import ApprovalRequired
from core.errors import as_app_error
from database import users
from database.jobs import Job
from database.users import User


async def review(bot: Bot, user: User, job: Job) -> None:
    await bot.send_message(
        config.ADMIN_TELEGRAM_ID,
        **views.review_text(user.name, job.track),
        reply_markup=views.review_controls(job.id),
    )


async def report(bot: Bot, message: Message, e: Exception) -> None:
    if isinstance(e, ApprovalRequired):
        requester = users.get(e.request.user_id)
        await bot.send_message(
            e.owner.telegram_id,
            **views.request_text(requester.name, e.library.name),
            reply_markup=views.request_controls(e.request.id),
        )
        await message.reply_text(**views.waiting(str(e)))
        return
    await message.reply_text(**views.error_text(as_app_error(e)))
