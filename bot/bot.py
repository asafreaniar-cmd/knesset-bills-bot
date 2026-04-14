"""
bot/bot.py — Application factory.
Wires all handlers to the Application instance.
"""
from __future__ import annotations

import re

from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
)

import config
from bot.handlers import (
    cmd_start, cmd_help, cmd_search, cmd_topic,
    cmd_person, cmd_recent, cmd_file, cmd_update,
    handle_text,
)
from bot.keyboards import ALL_BUTTONS


def create_application() -> Application:
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    # --- Commands ---
    app.add_handler(CommandHandler("start",  cmd_start))
    app.add_handler(CommandHandler("help",   cmd_help))
    app.add_handler(CommandHandler("search", cmd_search))
    app.add_handler(CommandHandler("topic",  cmd_topic))
    app.add_handler(CommandHandler("person", cmd_person))
    app.add_handler(CommandHandler("recent", cmd_recent))
    app.add_handler(CommandHandler("file",   cmd_file))
    app.add_handler(CommandHandler("update", cmd_update))

    # --- All non-command text messages (including keyboard buttons) ---
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text)
    )

    return app
