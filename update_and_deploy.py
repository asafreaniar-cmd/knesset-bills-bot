"""
update_and_deploy.py
--------------------
הרץ סקריפט זה מהמק כדי לעדכן את מאגר הצעות החוק ולפרוס ל-HuggingFace.

שימוש:
    python update_and_deploy.py

מה הסקריפט עושה:
    1. מוריד הצעות חוק חדשות מה-API של הכנסת
    2. מוסיף אותן למסד הנתונים המקומי
    3. מעלה את ה-DB המעודכן ל-HuggingFace
    4. הבוט מתאתחל אוטומטית עם הנתונים החדשים
"""
from __future__ import annotations

import sys
import logging
from pathlib import Path

# הוסף את תיקיית הפרויקט ל-path
sys.path.insert(0, str(Path(__file__).parent))

from utils.logging_utils import setup_logging
setup_logging()
logger = logging.getLogger(__name__)


def main() -> None:
    import config
    from index.database import init_db, count_bills
    from fetch.fetch_bills import fetch_mk_bills
    from index.indexer import index_all

    logger.info("=" * 50)
    logger.info("עדכון מאגר הצעות חוק")
    logger.info("=" * 50)

    # 1. אתחול DB
    init_db()
    before = count_bills()
    logger.info(f"הצעות לפני עדכון: {before}")

    # 2. הורדת הצעות חדשות מה-API של הכנסת
    logger.info(f"מתחבר ל-API של הכנסת עבור {config.MK_NAME}...")
    records = fetch_mk_bills()
    if not records:
        logger.warning("לא נמצאו הצעות חוק — בדוק חיבור לאינטרנט.")
        return

    logger.info(f"נמצאו {len(records)} הצעות ב-API")

    # 3. אינדוקס — רק חדשות (force=False מדלג על קיימות)
    added = index_all(records, force=False)
    after = count_bills()
    logger.info(f"הוספו: {added} | סה\"כ עכשיו: {after}")

    if added == 0:
        logger.info("אין הצעות חדשות — המאגר עדכני. לא נדרש פריסה מחדש.")
        return

    # 4. העלאה ל-HuggingFace
    logger.info("מעלה DB מעודכן ל-HuggingFace...")
    _upload_to_hf(config.DB_PATH)
    logger.info("✅ הושלם! הבוט יתאתחל תוך כמה דקות עם הנתונים החדשים.")


def _upload_to_hf(db_path: Path) -> None:
    try:
        from huggingface_hub import HfApi
        import os
        from dotenv import load_dotenv
        load_dotenv()

        token = os.getenv("HF_TOKEN")
        repo_id = os.getenv("HF_REPO_ID", "asafreaniar/knesset-bills-bot")

        if not token:
            logger.error(
                "לא נמצא HF_TOKEN בקובץ .env — הוסף שורה: HF_TOKEN=hf_..."
            )
            return

        api = HfApi(token=token)
        api.upload_file(
            path_or_fileobj=str(db_path),
            path_in_repo="data/db/bills.db",
            repo_id=repo_id,
            repo_type="space",
            commit_message=f"Update bills DB",
        )
        logger.info(f"  ✓ הועלה ל-{repo_id}")

        # Restart the Space so it picks up the new DB immediately
        api.restart_space(repo_id=repo_id)
        logger.info("  ✓ הספייס אותחל מחדש")

    except ImportError:
        logger.error("huggingface_hub לא מותקן — הרץ: pip install huggingface_hub")
    except Exception as exc:
        logger.error(f"שגיאה בהעלאה ל-HuggingFace: {exc}")


if __name__ == "__main__":
    main()
