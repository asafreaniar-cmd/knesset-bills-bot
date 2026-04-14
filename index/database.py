"""
index/database.py
-----------------
SQLite schema, init, and all CRUD/query functions.

Search uses SQLite FTS5 with built-in BM25 ranking.
The virtual table `bills_fts` is kept in sync with `bills` via three triggers.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Optional

import config

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_DDL = """
PRAGMA journal_mode=WAL;

-- Main bills table
CREATE TABLE IF NOT EXISTS bills (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    bill_id            INTEGER UNIQUE NOT NULL,   -- Knesset OData BillID
    knesset_num        INTEGER,
    bill_name          TEXT,
    bill_number        TEXT,
    sub_type           TEXT,
    date               TEXT,                       -- YYYY-MM-DD or NULL
    status_id          INTEGER,
    status             TEXT,
    publication_series TEXT,
    summary_law        TEXT,                       -- Knesset-provided summary
    summary            TEXT,                       -- AI-generated summary
    essence            TEXT,                       -- AI-generated one-liner
    first_initiator    TEXT,
    all_initiators     TEXT,                       -- JSON array
    bill_url           TEXT,
    doc_url            TEXT,
    local_file         TEXT,
    extracted_text     TEXT,
    indexed_at         TEXT NOT NULL
);

-- Full-text search (FTS5 with BM25)
CREATE VIRTUAL TABLE IF NOT EXISTS bills_fts USING fts5(
    bill_name,
    summary,
    essence,
    extracted_text,
    all_initiators,
    tokenize='unicode61 remove_diacritics 1'
);

-- Triggers to keep FTS in sync
CREATE TRIGGER IF NOT EXISTS bills_fts_insert
AFTER INSERT ON bills BEGIN
    INSERT INTO bills_fts(rowid, bill_name, summary, essence, extracted_text, all_initiators)
    VALUES (new.id, new.bill_name, new.summary, new.essence,
            new.extracted_text, new.all_initiators);
END;

CREATE TRIGGER IF NOT EXISTS bills_fts_update
AFTER UPDATE ON bills BEGIN
    INSERT INTO bills_fts(bills_fts, rowid, bill_name, summary, essence,
                          extracted_text, all_initiators)
    VALUES ('delete', old.id, old.bill_name, old.summary, old.essence,
            old.extracted_text, old.all_initiators);
    INSERT INTO bills_fts(rowid, bill_name, summary, essence, extracted_text, all_initiators)
    VALUES (new.id, new.bill_name, new.summary, new.essence,
            new.extracted_text, new.all_initiators);
END;

CREATE TRIGGER IF NOT EXISTS bills_fts_delete
BEFORE DELETE ON bills BEGIN
    INSERT INTO bills_fts(bills_fts, rowid, bill_name, summary, essence,
                          extracted_text, all_initiators)
    VALUES ('delete', old.id, old.bill_name, old.summary, old.essence,
            old.extracted_text, old.all_initiators);
END;
"""


# ---------------------------------------------------------------------------
# Connection helper
# ---------------------------------------------------------------------------

def _conn(db_path: Path = config.DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path = config.DB_PATH) -> None:
    """Create tables / triggers if they do not exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _conn(db_path) as conn:
        conn.executescript(_DDL)


# ---------------------------------------------------------------------------
# Existence check
# ---------------------------------------------------------------------------

def bill_exists(bill_id: int, db_path: Path = config.DB_PATH) -> bool:
    with _conn(db_path) as conn:
        row = conn.execute(
            "SELECT id FROM bills WHERE bill_id = ?", (bill_id,)
        ).fetchone()
        return row is not None


# ---------------------------------------------------------------------------
# Insert / update
# ---------------------------------------------------------------------------

def upsert_bill(
    *,
    bill_id: int,
    knesset_num: Optional[int],
    bill_name: str,
    bill_number: Optional[str],
    sub_type: Optional[str],
    date: Optional[str],
    status_id: Optional[int],
    status: str,
    publication_series: Optional[str],
    summary_law: Optional[str],
    summary: Optional[str],
    essence: Optional[str],
    first_initiator: str,
    all_initiators: list[str],
    bill_url: str,
    doc_url: Optional[str],
    local_file: Optional[str],
    extracted_text: str,
    indexed_at: str,
    db_path: Path = config.DB_PATH,
) -> None:
    """Insert or replace a bill record (and automatically update FTS via triggers)."""
    with _conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO bills
              (bill_id, knesset_num, bill_name, bill_number, sub_type, date,
               status_id, status, publication_series, summary_law,
               summary, essence, first_initiator, all_initiators,
               bill_url, doc_url, local_file, extracted_text, indexed_at)
            VALUES
              (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(bill_id) DO UPDATE SET
              knesset_num        = excluded.knesset_num,
              bill_name          = excluded.bill_name,
              bill_number        = excluded.bill_number,
              sub_type           = excluded.sub_type,
              date               = excluded.date,
              status_id          = excluded.status_id,
              status             = excluded.status,
              publication_series = excluded.publication_series,
              summary_law        = excluded.summary_law,
              summary            = excluded.summary,
              essence            = excluded.essence,
              first_initiator    = excluded.first_initiator,
              all_initiators     = excluded.all_initiators,
              bill_url           = excluded.bill_url,
              doc_url            = excluded.doc_url,
              local_file         = excluded.local_file,
              extracted_text     = excluded.extracted_text,
              indexed_at         = excluded.indexed_at
            """,
            (
                bill_id, knesset_num, bill_name, bill_number, sub_type, date,
                status_id, status, publication_series, summary_law,
                summary, essence, first_initiator,
                json.dumps(all_initiators, ensure_ascii=False),
                bill_url, doc_url, local_file, extracted_text, indexed_at,
            ),
        )


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def get_all_bills(db_path: Path = config.DB_PATH) -> list[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            "SELECT * FROM bills ORDER BY date DESC NULLS LAST"
        ).fetchall()


def get_bill_by_id(bill_id: int, db_path: Path = config.DB_PATH) -> Optional[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            "SELECT * FROM bills WHERE bill_id = ?", (bill_id,)
        ).fetchone()


def get_recent_bills(limit: int = 5, db_path: Path = config.DB_PATH) -> list[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            "SELECT * FROM bills ORDER BY indexed_at DESC LIMIT ?", (limit,)
        ).fetchall()


def search_fts(query: str, limit: int = 3, db_path: Path = config.DB_PATH) -> list[sqlite3.Row]:
    """
    Full-text search using FTS5 BM25 ranking.
    Returns up to `limit` rows from the `bills` table, best-match first.
    """
    with _conn(db_path) as conn:
        return conn.execute(
            """
            SELECT b.*
            FROM bills b
            JOIN bills_fts f ON b.id = f.rowid
            WHERE bills_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (query, limit),
        ).fetchall()


def search_by_submitter(name: str, limit: int = 10, db_path: Path = config.DB_PATH) -> list[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            """
            SELECT * FROM bills
            WHERE first_initiator LIKE ?
               OR all_initiators  LIKE ?
            ORDER BY date DESC NULLS LAST
            LIMIT ?
            """,
            (f"%{name}%", f"%{name}%", limit),
        ).fetchall()


def search_by_status(status: str, limit: int = 10, db_path: Path = config.DB_PATH) -> list[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            "SELECT * FROM bills WHERE status LIKE ? ORDER BY date DESC NULLS LAST LIMIT ?",
            (f"%{status}%", limit),
        ).fetchall()


def search_by_date_range(
    from_date: str,
    to_date: str,
    db_path: Path = config.DB_PATH,
) -> list[sqlite3.Row]:
    with _conn(db_path) as conn:
        return conn.execute(
            """
            SELECT * FROM bills
            WHERE date IS NOT NULL AND date BETWEEN ? AND ?
            ORDER BY date DESC
            """,
            (from_date, to_date),
        ).fetchall()


def search_by_legislation_stage(
    stage: str, limit: int = 10, db_path: Path = config.DB_PATH
) -> list[sqlite3.Row]:
    """Alias of search_by_status — 'stage' and 'status' map to the same column."""
    return search_by_status(stage, limit, db_path)


def find_bill_file(query: str, db_path: Path = config.DB_PATH) -> Optional[sqlite3.Row]:
    """
    Try to locate a bill for file retrieval.
    Checks: exact bill_id → partial bill_name → FTS fallback.
    """
    with _conn(db_path) as conn:
        # Try numeric bill_id
        if query.strip().isdigit():
            row = conn.execute(
                "SELECT * FROM bills WHERE bill_id = ?", (int(query),)
            ).fetchone()
            if row:
                return row

        # Partial name match
        row = conn.execute(
            "SELECT * FROM bills WHERE bill_name LIKE ? LIMIT 1",
            (f"%{query}%",),
        ).fetchone()
        if row:
            return row

    # FTS fallback
    results = search_fts(query, limit=1, db_path=db_path)
    return results[0] if results else None


def count_bills(db_path: Path = config.DB_PATH) -> int:
    with _conn(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM bills").fetchone()
        return row["n"] if row else 0
