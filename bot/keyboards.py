"""
bot/keyboards.py — All keyboard layouts for the bot.
"""
from telegram import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove

# ---------------------------------------------------------------------------
# Button labels (constants so handlers can match them reliably)
# ---------------------------------------------------------------------------

BTN_SEARCH      = "🔍 חיפוש הצעת חוק"
BTN_TOPIC       = "📚 הצעות לפי נושא"
BTN_SUBMITTER   = "👤 לפי מגיש"
BTN_RECENT      = "🕐 הצעות אחרונות"
BTN_FILE        = "📂 שליפת קובץ מלא"
BTN_UPDATE      = "🔄 עדכון מאגר"

ALL_BUTTONS = {BTN_SEARCH, BTN_TOPIC, BTN_SUBMITTER, BTN_RECENT, BTN_FILE, BTN_UPDATE}

# ---------------------------------------------------------------------------
# Keyboard layouts
# ---------------------------------------------------------------------------

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(BTN_SEARCH),    KeyboardButton(BTN_TOPIC)],
        [KeyboardButton(BTN_SUBMITTER), KeyboardButton(BTN_RECENT)],
        [KeyboardButton(BTN_FILE),      KeyboardButton(BTN_UPDATE)],
    ],
    resize_keyboard=True,
    is_persistent=True,
)

REMOVE_KEYBOARD = ReplyKeyboardRemove()
