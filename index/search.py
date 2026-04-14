"""
index/search.py
---------------
All search entry points used by the bot.
Wraps database.py queries and returns structured SearchResult objects.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import config
from index import database as db

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class SearchResult:
    bill_id: int
    bill_name: str
    bill_number: Optional[str]
    sub_type: Optional[str]
    date: str
    status: str
    first_initiator: str
    all_initiators: list[str]
    summary: str
    essence: str
    bill_url: str
    local_file: Optional[str]
    doc_url: Optional[str]

    def format_message(self, index: int, total: int) -> str:
        """Return a formatted Hebrew Telegram message (plain text, no Markdown)."""
        initiators_str = "، ".join(self.all_initiators) if self.all_initiators else self.first_initiator
        bill_num_str = f"מס' {self.bill_number}" if self.bill_number else ""
        sub_type_str = self.sub_type or "לא נמצא"

        return (
            f"📄 הצעת חוק {index} מתוך {total}\n"
            f"{'─' * 30}\n"
            f"📋 שם ההצעה: {self.bill_name}\n"
            f"{'🔢 מספר: ' + bill_num_str + chr(10) if bill_num_str else ''}"
            f"📁 סוג: {sub_type_str}\n"
            f"📅 תאריך: {self.date}\n"
            f"👤 מגיש ראשון: {self.first_initiator}\n"
            f"👥 כל היוזמים: {initiators_str}\n"
            f"🏛 שלב חקיקה: {self.status}\n"
            f"📌 סטטוס: {self.status}\n\n"
            f"📝 סיכום קצר:\n{self.summary}\n\n"
            f"✅ תמצית: {self.essence}\n\n"
            f"🔗 קישור: {self.bill_url}"
        )


def _row_to_result(row: sqlite3.Row) -> SearchResult:
    try:
        initiators = json.loads(row["all_initiators"] or "[]")
    except (json.JSONDecodeError, TypeError):
        initiators = [row["first_initiator"] or "לא נמצא"]

    # Resolve local_file: DB may contain absolute paths from a different machine.
    # Always resolve by filename inside config.RAW_DIR so it works in any environment.
    local_file: Optional[str] = None
    if row["local_file"]:
        stored = Path(row["local_file"])
        candidate = config.RAW_DIR / stored.name
        if candidate.exists():
            local_file = str(candidate)
        elif stored.exists():
            local_file = str(stored)

    return SearchResult(
        bill_id=row["bill_id"],
        bill_name=row["bill_name"] or "לא נמצא",
        bill_number=row["bill_number"],
        sub_type=row["sub_type"],
        date=row["date"] or "לא נמצא",
        status=row["status"] or "לא נמצא",
        first_initiator=row["first_initiator"] or "לא נמצא",
        all_initiators=initiators,
        summary=row["summary"] or row["summary_law"] or "לא נמצא",
        essence=row["essence"] or "לא נמצא",
        bill_url=row["bill_url"] or "",
        local_file=local_file,
        doc_url=row["doc_url"],
    )


# ---------------------------------------------------------------------------
# Public search functions
# ---------------------------------------------------------------------------

def free_search(
    query: str,
    limit: int = config.MAX_SEARCH_RESULTS,
    db_path: Path = config.DB_PATH,
) -> list[SearchResult]:
    """
    Full-text search using SQLite FTS5 BM25.
    Falls back to LIKE search if FTS returns nothing.
    """
    # Sanitise the query for FTS5 (escape double-quotes)
    fts_query = query.replace('"', '""')

    rows = db.search_fts(fts_query, limit=limit, db_path=db_path)
    if not rows:
        # Fallback: LIKE on bill_name
        logger.debug(f"FTS returned no results for '{query}', falling back to LIKE")
        with db._conn(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM bills WHERE bill_name LIKE ? ORDER BY date DESC NULLS LAST LIMIT ?",
                (f"%{query}%", limit),
            ).fetchall()
    return [_row_to_result(r) for r in rows]


def search_by_topic(
    topic: str,
    limit: int = config.MAX_SEARCH_RESULTS,
    db_path: Path = config.DB_PATH,
) -> list[SearchResult]:
    """Semantic-ish topic search — uses FTS5 BM25 on full text + name + summary."""
    return free_search(topic, limit=limit, db_path=db_path)


def search_by_submitter(
    name: str,
    limit: int = 10,
    db_path: Path = config.DB_PATH,
) -> list[SearchResult]:
    rows = db.search_by_submitter(name, limit=limit, db_path=db_path)
    return [_row_to_result(r) for r in rows]


def search_by_status(
    status: str,
    limit: int = 10,
    db_path: Path = config.DB_PATH,
) -> list[SearchResult]:
    rows = db.search_by_status(status, limit=limit, db_path=db_path)
    return [_row_to_result(r) for r in rows]


def get_recent(
    limit: int = 5,
    db_path: Path = config.DB_PATH,
) -> list[SearchResult]:
    rows = db.get_recent_bills(limit=limit, db_path=db_path)
    return [_row_to_result(r) for r in rows]


def find_for_file(
    query: str,
    db_path: Path = config.DB_PATH,
) -> Optional[SearchResult]:
    row = db.find_bill_file(query, db_path=db_path)
    return _row_to_result(row) if row else None
