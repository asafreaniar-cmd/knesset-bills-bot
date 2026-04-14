---
title: Knesset Bills Bot
emoji: 🏛
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# בוט כנסת — הצעות חוק

בוט טלגרם לחיפוש הצעות חוק של ח"כ יונתן מישרקי בכנסת ה-25.

## הגדרת Secrets נדרשת

ב-Settings → Variables and secrets של ה-Space, הוסף:
- `TELEGRAM_BOT_TOKEN` — הטוקן שקיבלת מ-BotFather
- `GEMINI_API_KEY` — (אופציונלי) לסיכומי AI
