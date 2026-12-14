import asyncio
import logging
import shutil

from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

import config
from bot import buttons, cards, commands, jellyfin, videos, views
from bot.auth import registered
from core import layout
from core import videos as core_videos
from database import db

REQUIRED_TOOLS = ("ffmpeg", "ffprobe", "deno")

COMMANDS = {
    ("help", "h"): commands.on_help,
    ("start", "join"): commands.on_start,
    ("save", "s"): cards.on_save,
    ("lookup", "l"): cards.on_lookup,
    ("cancel", "c"): commands.on_cancel,
    ("delete", "d"): commands.on_delete,
    ("ls", "list"): commands.on_ls,
    ("ss", "serverstatistics", "server"): commands.on_server,
    ("lib", "libs", "library"): commands.on_lib,
    ("sub",): commands.on_sub,
    ("unsub",): commands.on_unsub,
    ("invite", "i"): commands.on_invite,
    ("user", "users", "u"): commands.on_user,
    ("max", "m"): commands.on_max,
    ("pm",): commands.on_pm,
    ("lease",): commands.on_lease,
    ("v", "videos"): videos.on_videos,
    ("jf", "jellyfin"): registered(jellyfin.on_jellyfin),
    ("paths",): commands.on_paths,
    ("formats",): commands.on_formats,
    ("log",): commands.on_log,
}
PM_CAPTION = r"^/pm(\s|$)"
SWEEP_SECONDS = 300

log = logging.getLogger(__name__)


async def _maintain_forever(app: Application) -> None:
    while True:
        try:
            removed = await asyncio.to_thread(core_videos.sweep)
            if removed:
                log.info("expired %s videos", removed)
        except Exception:
            log.exception("video sweep failed")
        await jellyfin.sync(app.bot)
        await asyncio.sleep(SWEEP_SECONDS)


async def _start(app: Application) -> None:
    await app.bot.set_my_commands(views.MENU)
    app.create_task(_maintain_forever(app))


def run() -> None:
    if not config.TELEGRAM_TOKEN or not config.ADMIN_TELEGRAM_ID:
        raise SystemExit("TELEGRAM_TOKEN and ADMIN_TELEGRAM_ID must be set")
    missing = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]
    if missing:
        raise SystemExit(f"not found on PATH: {', '.join(missing)} (restart the terminal after installing)")
    broken = layout.problems()
    if broken:
        raise SystemExit("storage is not usable:\n  " + "\n  ".join(broken))
    db.init()
    created = layout.repair()
    for name, path in layout.mapping():
        log.info("%-16s %s", name, path)
    log.info("repaired %s missing folders", created)
    private = filters.ChatType.PRIVATE
    app = Application.builder().token(config.TELEGRAM_TOKEN).concurrent_updates(True).post_init(_start).build()
    for names, handler in COMMANDS.items():
        app.add_handler(CommandHandler(list(names), handler, filters=private))
    app.add_handler(MessageHandler(private & filters.PHOTO & filters.CaptionRegex(PM_CAPTION), commands.on_pm))
    app.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, cards.on_text))
    app.add_handler(CallbackQueryHandler(buttons.on_button))
    app.run_polling()
