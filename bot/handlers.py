"""
bot/handlers.py
---------------
All message and command handlers for the Knesset Bills Bot.

State machine (stored in context.user_data["state"]):
  STATE_SEARCH    — waiting for free-text search query
  STATE_TOPIC     — waiting for topic query
  STATE_SUBMITTER — waiting for submitter name
  STATE_FILE      — waiting for bill name/number for file retrieval
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

import config
from bot.keyboards import (
    MAIN_KEYBOARD, REMOVE_KEYBOARD,
    BTN_SEARCH, BTN_TOPIC, BTN_SUBMITTER, BTN_RECENT, BTN_FILE, BTN_UPDATE,
    ALL_BUTTONS,
)
from index import search as search_mod
from index.search import SearchResult

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# State constants
# ---------------------------------------------------------------------------
STATE_SEARCH    = "WAIT_SEARCH"
STATE_TOPIC     = "WAIT_TOPIC"
STATE_SUBMITTER = "WAIT_SUBMITTER"
STATE_FILE      = "WAIT_FILE"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _send_result(
    update: Update,
    result: SearchResult,
    index: int,
    total: int,
) -> None:
    """Send one search result as a text message + attached file."""
    msg = result.format_message(index, total)
    await update.message.reply_text(msg, reply_markup=MAIN_KEYBOARD)

    # Attach source file(s)
    if result.local_file:
        fp = Path(result.local_file)
        if fp.exists():
            # Send Word file
            try:
                with open(fp, "rb") as fh:
                    await update.message.reply_document(
                        document=fh,
                        filename=fp.name,
                        caption="📎 מצורף: קובץ Word",
                    )
            except Exception as exc:
                logger.warning(f"Could not send DOCX {fp}: {exc}")

            # Convert and send PDF
            from utils.files import convert_docx_to_pdf
            pdf_path = await asyncio.to_thread(convert_docx_to_pdf, fp)
            if pdf_path and pdf_path.exists():
                try:
                    with open(pdf_path, "rb") as fh:
                        await update.message.reply_document(
                            document=fh,
                            filename=pdf_path.name,
                            caption="📎 מצורף: קובץ PDF",
                        )
                except Exception as exc:
                    logger.warning(f"Could not send PDF {pdf_path}: {exc}")
        else:
            await update.message.reply_text(
                f"⚠️ הקובץ אינו זמין מקומית. "
                f"קישור למסמך: {result.doc_url or result.bill_url}"
            )
    elif result.doc_url:
        # Download DOCX from URL, attach it, then convert and attach PDF
        import tempfile
        from utils.files import download_file, convert_docx_to_pdf

        url = result.doc_url
        filename = url.split("/")[-1]
        if not filename.lower().endswith(".docx"):
            filename = f"bill_{result.bill_id}.docx"

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / filename
            ok = await asyncio.to_thread(download_file, url, tmp_path)
            if ok and tmp_path.exists():
                try:
                    with open(tmp_path, "rb") as fh:
                        await update.message.reply_document(
                            document=fh,
                            filename=filename,
                            caption="📎 מצורף: קובץ Word",
                        )
                except Exception as exc:
                    logger.warning(f"Could not send DOCX from URL: {exc}")

                pdf_path = await asyncio.to_thread(convert_docx_to_pdf, tmp_path)
                if pdf_path and pdf_path.exists():
                    try:
                        with open(pdf_path, "rb") as fh:
                            await update.message.reply_document(
                                document=fh,
                                filename=pdf_path.name,
                                caption="📎 מצורף: קובץ PDF",
                            )
                    except Exception as exc:
                        logger.warning(f"Could not send PDF from URL: {exc}")
            else:
                await update.message.reply_text(
                    f"📎 קישור לקובץ המקור:\n{url}"
                )
    elif result.bill_url:
        await update.message.reply_text(
            f"🔗 קישור לדף ההצעה בכנסת:\n{result.bill_url}"
        )


async def _send_results(update: Update, results: list[SearchResult]) -> None:
    if not results:
        await update.message.reply_text(
            "😕 לא נמצאו הצעות חוק תואמות. נסה מילים אחרות.",
            reply_markup=MAIN_KEYBOARD,
        )
        return
    total = len(results)
    for i, result in enumerate(results, start=1):
        await _send_result(update, result, i, total)


def _clear_state(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("state", None)


# ---------------------------------------------------------------------------
# /start  /help
# ---------------------------------------------------------------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _clear_state(context)
    await update.message.reply_text(
        "שלום! 👋\n\n"
        "אני בוט לחיפוש הצעות חוק של הכנסת ה-25 — "
        f"הצעות מאת {config.MK_NAME}.\n\n"
        "בחר פעולה מהתפריט:",
        reply_markup=MAIN_KEYBOARD,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _clear_state(context)
    await update.message.reply_text(
        "📖 עזרה\n\n"
        "פקודות זמינות:\n"
        "/search — חיפוש חופשי\n"
        "/topic  — חיפוש לפי נושא\n"
        "/person — חיפוש לפי מגיש\n"
        "/recent — הצעות אחרונות\n"
        "/file   — שליפת קובץ מלא\n"
        "/update — עדכון המאגר מהכנסת\n"
        "/help   — עזרה זו\n\n"
        "או לחץ על כפתור בתפריט 👇",
        reply_markup=MAIN_KEYBOARD,
    )


# ---------------------------------------------------------------------------
# /search
# ---------------------------------------------------------------------------

async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["state"] = STATE_SEARCH
    await update.message.reply_text(
        "🔍 הקלד מילות חיפוש:",
        reply_markup=REMOVE_KEYBOARD,
    )


# ---------------------------------------------------------------------------
# /topic
# ---------------------------------------------------------------------------

async def cmd_topic(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["state"] = STATE_TOPIC
    await update.message.reply_text(
        "📚 הקלד נושא לחיפוש (לדוגמה: דיור, בריאות, חינוך):",
        reply_markup=REMOVE_KEYBOARD,
    )


# ---------------------------------------------------------------------------
# /person
# ---------------------------------------------------------------------------

async def cmd_person(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["state"] = STATE_SUBMITTER
    await update.message.reply_text(
        "👤 הקלד שם המגיש לחיפוש:",
        reply_markup=REMOVE_KEYBOARD,
    )


# ---------------------------------------------------------------------------
# /recent
# ---------------------------------------------------------------------------

async def cmd_recent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _clear_state(context)
    await update.message.reply_text("⏳ טוען הצעות אחרונות…")
    results = await asyncio.to_thread(search_mod.get_recent, 5)
    await _send_results(update, results)


# ---------------------------------------------------------------------------
# /file
# ---------------------------------------------------------------------------

async def cmd_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["state"] = STATE_FILE
    await update.message.reply_text(
        "📂 הקלד שם ההצעה, מספרה, או מילות מפתח לשליפת הקובץ:",
        reply_markup=REMOVE_KEYBOARD,
    )


# ---------------------------------------------------------------------------
# /update  — re-fetch from Knesset and re-index
# ---------------------------------------------------------------------------

async def cmd_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _clear_state(context)
    from index.database import count_bills
    total = count_bills()

    github_token = os.getenv("GITHUB_TOKEN", "")
    github_repo  = os.getenv("GITHUB_REPO", "")

    if not github_token or not github_repo:
        await update.message.reply_text(
            f"📊 מצב המאגר: {total} הצעות חוק.\n\n"
            f"⚙️ עדכון אוטומטי לא מוגדר עדיין.",
            reply_markup=MAIN_KEYBOARD,
        )
        return

    import requests as _req
    try:
        resp = _req.post(
            f"https://api.github.com/repos/{github_repo}/actions/workflows/update_bills.yml/dispatches",
            headers={
                "Authorization": f"Bearer {github_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            json={"ref": "main"},
            timeout=10,
        )
        if resp.status_code == 204:
            await update.message.reply_text(
                f"🔄 עדכון הופעל בהצלחה!\n"
                f"מצב נוכחי: {total} הצעות חוק.\n\n"
                f"⏳ הבוט יתעדכן תוך כ-3-5 דקות.",
                reply_markup=MAIN_KEYBOARD,
            )
        else:
            await update.message.reply_text(
                f"❌ שגיאה בהפעלת העדכון ({resp.status_code}).",
                reply_markup=MAIN_KEYBOARD,
            )
    except Exception as exc:
        logger.exception("GitHub dispatch error")
        await update.message.reply_text(
            f"❌ שגיאת תקשורת עם GitHub: {exc}",
            reply_markup=MAIN_KEYBOARD,
        )


# ---------------------------------------------------------------------------
# Keyboard button dispatcher
# ---------------------------------------------------------------------------

async def handle_keyboard_button(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    text = update.message.text.strip()

    if text == BTN_SEARCH:
        context.user_data["state"] = STATE_SEARCH
        await update.message.reply_text("🔍 הקלד מילות חיפוש:", reply_markup=REMOVE_KEYBOARD)

    elif text == BTN_TOPIC:
        context.user_data["state"] = STATE_TOPIC
        await update.message.reply_text(
            "📚 הקלד נושא לחיפוש:", reply_markup=REMOVE_KEYBOARD
        )

    elif text == BTN_SUBMITTER:
        context.user_data["state"] = STATE_SUBMITTER
        await update.message.reply_text("👤 הקלד שם המגיש:", reply_markup=REMOVE_KEYBOARD)

    elif text == BTN_RECENT:
        _clear_state(context)
        await update.message.reply_text("⏳ טוען הצעות אחרונות…")
        results = await asyncio.to_thread(search_mod.get_recent, 5)
        await _send_results(update, results)

    elif text == BTN_FILE:
        context.user_data["state"] = STATE_FILE
        await update.message.reply_text(
            "📂 הקלד שם ההצעה, מספרה, או מילות מפתח:",
            reply_markup=REMOVE_KEYBOARD,
        )

    elif text == BTN_UPDATE:
        await cmd_update(update, context)


# ---------------------------------------------------------------------------
# Free-text input (state machine)
# ---------------------------------------------------------------------------

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.strip()

    # If this is a keyboard button, route to button handler
    if text in ALL_BUTTONS:
        await handle_keyboard_button(update, context)
        return

    state = context.user_data.get("state")
    _clear_state(context)

    if state == STATE_SEARCH:
        await update.message.reply_text(f"🔍 מחפש: {text}…")
        results = await asyncio.to_thread(search_mod.free_search, text)
        await _send_results(update, results)

    elif state == STATE_TOPIC:
        await update.message.reply_text(f"📚 מחפש לפי נושא: {text}…")
        results = await asyncio.to_thread(search_mod.search_by_topic, text)
        await _send_results(update, results)

    elif state == STATE_SUBMITTER:
        await update.message.reply_text(f"👤 מחפש הצעות של: {text}…")
        results = await asyncio.to_thread(search_mod.search_by_submitter, text)
        await _send_results(update, results)

    elif state == STATE_FILE:
        await update.message.reply_text(f"📂 מאתר קובץ עבור: {text}…")
        result = await asyncio.to_thread(search_mod.find_for_file, text)
        if result:
            await _send_result(update, result, 1, 1)
        else:
            await update.message.reply_text(
                "😕 לא נמצאה הצעת חוק תואמת.", reply_markup=MAIN_KEYBOARD
            )

    else:
        # No state — treat as free search
        await update.message.reply_text(f"🔍 מחפש: {text}…")
        results = await asyncio.to_thread(search_mod.free_search, text)
        await _send_results(update, results)
