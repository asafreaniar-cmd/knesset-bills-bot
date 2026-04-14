"""
index/indexer.py
----------------
Takes FullBillRecord objects (from fetch/), extracts text from downloaded
files, optionally generates AI summaries via Gemini, and stores everything
in the SQLite database.

Run standalone:
    python -m index.indexer [--force]
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import config
from fetch.fetch_bills import FullBillRecord
from index import database as db
from utils.files import extract_text

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Gemini summary generation (optional)
# ---------------------------------------------------------------------------

_SUMMARY_PROMPT = """\
אתה מנתח הצעות חוק של הכנסת הישראלית.
מהטקסט הבא כתוב:
1. summary: סיכום קצר של תוכן ההצעה (2-3 משפטים בעברית, עובדתי בלבד, ללא המצאות)
2. essence: תמצית אחת תמציתית (משפט אחד בלבד בעברית)

כללים:
- אל תמציא. אם משהו לא מוזכר בטקסט, אל תכתוב אותו.
- הישאר עובדתי.
- החזר JSON בלבד (ללא טקסט נוסף):
{{"summary": "...", "essence": "..."}}

טקסט ההצעה:
\"\"\"
{text}
\"\"\"
"""


def _gemini_summary(text: str) -> dict[str, str]:
    """
    Call Gemini to generate summary + essence.
    Returns {"summary": ..., "essence": ...} or empty dict on failure.
    """
    if not config.GEMINI_API_KEY:
        return {}
    try:
        from google import genai
        from google.genai import types as gtypes
    except ImportError:
        logger.warning("google-genai not installed — skipping AI summary")
        return {}

    snippet = text[: config.GEMINI_TEXT_LIMIT]
    prompt = _SUMMARY_PROMPT.format(text=snippet)

    try:
        client = genai.Client(api_key=config.GEMINI_API_KEY)
        resp = client.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=prompt,
            config=gtypes.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )
        raw = resp.text.strip()
        # Strip possible markdown fences
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.MULTILINE)
        raw = re.sub(r"\s*```$", "", raw, flags=re.MULTILINE)
        data = json.loads(raw)
        return {
            "summary": (data.get("summary") or "").strip(),
            "essence": (data.get("essence") or "").strip(),
        }
    except Exception as exc:
        logger.warning(f"Gemini summary error: {exc}")
        return {}


def _fallback_summary(
    text: str,
    summary_law: Optional[str],
    max_chars: int = 400,
) -> dict[str, str]:
    """
    If Gemini is not available, use the Knesset-provided SummaryLaw field
    or fall back to the first few hundred characters of extracted text.
    """
    summary = ""
    essence = ""

    if summary_law and summary_law.strip():
        summary = summary_law.strip()
        # Essence = first sentence or first 120 chars
        first_sentence = summary.split(".")[0].strip()
        essence = first_sentence if len(first_sentence) < 150 else summary[:120] + "…"
    elif text:
        snippet = text.strip()[:max_chars].replace("\n", " ")
        summary = snippet + ("…" if len(text.strip()) > max_chars else "")
        essence = text.strip()[:120].replace("\n", " ") + "…"

    return {"summary": summary or "לא נמצא", "essence": essence or "לא נמצא"}


# ---------------------------------------------------------------------------
# Per-record indexing
# ---------------------------------------------------------------------------

def index_record(
    record: FullBillRecord,
    force: bool = False,
    db_path: Path = config.DB_PATH,
) -> bool:
    """
    Index a single FullBillRecord into the database.
    Returns True if inserted/updated, False if skipped.
    """
    if not force and db.bill_exists(record.bill_id, db_path):
        logger.debug(f"  Already indexed: BillID={record.bill_id} — skipping")
        return False

    # 1. Extract text from local file
    extracted: str = ""
    if record.local_file:
        fp = Path(record.local_file)
        if fp.exists():
            extracted = extract_text(fp)
            if extracted:
                logger.debug(f"  Extracted {len(extracted)} chars from {fp.name}")
        else:
            logger.warning(f"  Local file not found: {fp}")

    # 2. Generate summary
    ai = {}
    if extracted.strip():
        ai = _gemini_summary(extracted)

    if not ai.get("summary"):
        ai = _fallback_summary(extracted, record.summary_law)

    summary = ai.get("summary", "לא נמצא")
    essence = ai.get("essence", "לא נמצא")

    # 3. Store
    now = datetime.now(timezone.utc).isoformat()
    db.upsert_bill(
        bill_id=record.bill_id,
        knesset_num=record.knesset_num,
        bill_name=record.bill_name,
        bill_number=record.bill_number,
        sub_type=record.sub_type,
        date=record.date,
        status_id=record.status_id,
        status=record.status,
        publication_series=record.publication_series,
        summary_law=record.summary_law,
        summary=summary,
        essence=essence,
        first_initiator=record.first_initiator,
        all_initiators=record.all_initiators,
        bill_url=record.bill_url,
        doc_url=record.doc_url,
        local_file=record.local_file,
        extracted_text=extracted,
        indexed_at=now,
        db_path=db_path,
    )
    return True


# ---------------------------------------------------------------------------
# Batch indexer
# ---------------------------------------------------------------------------

def index_all(
    records: list[FullBillRecord],
    force: bool = False,
    db_path: Path = config.DB_PATH,
) -> int:
    """
    Index a list of FullBillRecord objects.
    Returns the number of newly inserted/updated records.
    """
    db.init_db(db_path)
    count = 0
    total = len(records)
    for i, record in enumerate(records, start=1):
        logger.info(f"Indexing [{i}/{total}]: BillID={record.bill_id} — {record.bill_name[:60]}")
        if index_record(record, force=force, db_path=db_path):
            count += 1
            logger.info(f"  ✓ Indexed")
        else:
            logger.info(f"  — Skipped (already indexed)")

    logger.info(f"\nIndexing complete: {count}/{total} records inserted/updated.")
    return count


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from utils.logging_utils import setup_logging
    from fetch.fetch_bills import fetch_mk_bills

    setup_logging()
    parser = argparse.ArgumentParser(description="Fetch and index Knesset bills")
    parser.add_argument("--force", action="store_true", help="Re-index already-stored bills")
    args = parser.parse_args()

    logger.info(f"Fetching bills for {config.MK_NAME} (Knesset {config.TARGET_KNESSET})…")
    records = fetch_mk_bills()
    if records:
        index_all(records, force=args.force)
    else:
        logger.warning("No records fetched.")
