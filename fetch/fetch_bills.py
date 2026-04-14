"""
fetch/fetch_bills.py
--------------------
Fetches Knesset bills from the OFFICIAL OData API:
  https://knesset.gov.il/Odata/ParliamentInfo.svc/

Algorithm:
  1. Page through KNS_BillInitiator → collect all BillIDs where
     PersonID = MK_PERSON_ID and Ordinal = 1 (first initiator).
  2. Batch-query KNS_Bill → keep only KnessetNum = TARGET_KNESSET.
  3. Per matched bill: fetch all initiators, resolve names, fetch documents.
  4. Re-verify Ordinal=1 belongs to our MK (defensive check).
  5. Download source files to data/raw/.

No scraping. No non-official sources. No data invention.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import requests

import config
from fetch.parser import (
    BillData, InitiatorData, DocumentData,
    parse_bill, parse_initiator, parse_document,
)
from utils.files import download_file

logger = logging.getLogger(__name__)

# URL template for bill detail page on the Knesset website
BILL_PAGE_URL = "https://www.knesset.gov.il/privatelaw/plaw_item.asp?billid={bill_id}"


# ---------------------------------------------------------------------------
# Full record (one per bill, ready for the database)
# ---------------------------------------------------------------------------

@dataclass
class FullBillRecord:
    bill_id: int
    knesset_num: int
    bill_name: str
    bill_number: Optional[str]      # PrivateNumber or Number from OData
    sub_type: Optional[str]         # e.g. "פרטית", "ממשלתית"
    date: Optional[str]             # YYYY-MM-DD
    status_id: Optional[int]
    status: str
    publication_series: Optional[str]
    summary_law: Optional[str]      # original Knesset summary if present
    first_initiator: str            # official name from DB
    all_initiators: list[str]       # ordered list (Ordinal asc)
    bill_url: str
    doc_url: Optional[str]
    local_file: Optional[str]       # absolute path after download
    extracted_text: str = ""        # populated by the indexer


# ---------------------------------------------------------------------------
# OData HTTP client
# ---------------------------------------------------------------------------

class ODataClient:
    """Thin wrapper around requests that handles paging, retries, rate limiting."""

    BASE = config.KNESSET_ODATA_BASE

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "User-Agent": "KnessetBillsBot/1.0 (non-commercial research)",
        })

    # ---- single request ---------------------------------------------------

    def _get(self, entity: str, params: dict) -> dict:
        """One HTTP GET with retry logic. Raises RuntimeError on final failure."""
        params = {**params, "$format": "json"}
        url = f"{self.BASE}/{entity}"

        for attempt in range(1, config.RETRY_ATTEMPTS + 1):
            try:
                time.sleep(config.RATE_LIMIT_DELAY)
                resp = self.session.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
                resp.raise_for_status()
                return resp.json()
            except requests.RequestException as exc:
                logger.warning(f"OData [{attempt}/{config.RETRY_ATTEMPTS}] {entity}: {exc}")
                if attempt < config.RETRY_ATTEMPTS:
                    time.sleep(config.RETRY_DELAY * attempt)

        raise RuntimeError(f"OData request failed: {url} params={params}")

    # ---- paged request ----------------------------------------------------

    def get_all(self, entity: str, filter_str: str) -> list[dict]:
        """
        Fetch all records matching filter_str, handling $skip/$top pagination.
        Returns a flat list of row dicts.
        """
        rows: list[dict] = []
        skip = 0

        while True:
            data = self._get(entity, {
                "$filter": filter_str,
                "$top":    config.ODATA_PAGE_SIZE,
                "$skip":   skip,
                "$inlinecount": "allpages",
            })
            page = data.get("value", [])
            rows.extend(page)
            total = int(data.get("odata.count", len(rows)))
            logger.debug(f"  {entity}: {len(rows)}/{total} records")
            if not page or len(rows) >= total:
                break
            skip += config.ODATA_PAGE_SIZE

        return rows

    # ---- convenience: single entity with $filter --------------------------

    def get_one(self, entity: str, filter_str: str) -> list[dict]:
        """Fetch one page (no paging needed for small result sets)."""
        data = self._get(entity, {"$filter": filter_str})
        return data.get("value", [])


# ---------------------------------------------------------------------------
# Specific fetch helpers
# ---------------------------------------------------------------------------

def _all_bill_ids_for_mk(client: ODataClient, person_id: int) -> list[int]:
    """
    Return every BillID where person_id is listed as Ordinal=1 (first initiator),
    across all Knesset sessions.
    """
    logger.info(f"Fetching BillInitiator records for PersonID={person_id}, Ordinal=1 …")
    rows = client.get_all(
        "KNS_BillInitiator",
        f"PersonID eq {person_id} and Ordinal eq 1",
    )
    ids = [r["BillID"] for r in rows]
    logger.info(f"  → {len(ids)} BillIDs found across all Knesset sessions")
    return ids


def _filter_bills_by_knesset(
    client: ODataClient,
    bill_ids: list[int],
    knesset_num: int,
    batch: int = 20,
) -> list[BillData]:
    """
    From bill_ids, return only those that belong to knesset_num.
    Uses batched OR filters to stay within URL limits.
    """
    matched: list[BillData] = []
    total_batches = (len(bill_ids) + batch - 1) // batch

    for i in range(0, len(bill_ids), batch):
        chunk = bill_ids[i : i + batch]
        or_clause = " or ".join(f"BillID eq {bid}" for bid in chunk)
        filter_str = f"KnessetNum eq {knesset_num} and ({or_clause})"
        rows = client.get_all("KNS_Bill", filter_str)
        for row in rows:
            matched.append(parse_bill(row))
        logger.info(
            f"  Batch {i // batch + 1}/{total_batches}: "
            f"{len(rows)} bills in Knesset {knesset_num}"
        )

    logger.info(f"  → {len(matched)} bills total in Knesset {knesset_num}")
    return matched


def _all_initiators_for_bill(
    client: ODataClient, bill_id: int
) -> list[InitiatorData]:
    rows = client.get_all("KNS_BillInitiator", f"BillID eq {bill_id}")
    return sorted(
        [parse_initiator(r) for r in rows],
        key=lambda x: x.ordinal,
    )


def _resolve_person_names(
    client: ODataClient, person_ids: list[int]
) -> dict[int, str]:
    """Return {person_id: 'FirstName LastName'} for all IDs in person_ids."""
    if not person_ids:
        return {}
    names: dict[int, str] = {}
    for i in range(0, len(person_ids), 10):
        chunk = person_ids[i : i + 10]
        or_clause = " or ".join(f"PersonID eq {pid}" for pid in chunk)
        rows = client.get_one("KNS_Person", or_clause)
        for row in rows:
            full = f"{row.get('FirstName', '')} {row.get('LastName', '')}".strip()
            names[row["PersonID"]] = full or "לא נמצא"
    return names


def _documents_for_bill(
    client: ODataClient, bill_id: int
) -> list[DocumentData]:
    rows = client.get_all("KNS_DocumentBill", f"BillID eq {bill_id}")
    return [parse_document(r) for r in rows if r.get("FilePath")]


def _pick_best_doc(docs: list[DocumentData]) -> Optional[DocumentData]:
    """
    Prefer PDF (ApplicationID=2) over DOC/DOCX (ApplicationID=1).
    Within the same format, prefer lower GroupTypeID (original bill text first).
    """
    if not docs:
        return None
    return min(
        docs,
        key=lambda d: (
            d.group_type_id or 999,
            0 if (d.application_id or 0) == 2 else 1,  # PDF first
        ),
    )


def _fetch_status_map(client: ODataClient) -> dict[int, str]:
    """Fetch KNS_Status table as {status_id: description}."""
    logger.info("Fetching status descriptions …")
    data = client._get("KNS_Status", {})
    return {r["StatusID"]: r.get("Desc", "לא נמצא") for r in data.get("value", [])}


# ---------------------------------------------------------------------------
# Main public function
# ---------------------------------------------------------------------------

def fetch_mk_bills(
    person_id: int = config.MK_PERSON_ID,
    knesset_num: int = config.TARGET_KNESSET,
) -> list[FullBillRecord]:
    """
    Full pipeline: fetch, verify, download.

    Returns a list of FullBillRecord for bills in `knesset_num`
    where `person_id` is confirmed as the FIRST initiator (Ordinal=1).
    Bills where we cannot confirm first-initiator status are SKIPPED
    and logged (never silently included).
    """
    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    client = ODataClient()

    # ── Step 1: all BillIDs for this MK as first initiator ──────────────
    all_ids = _all_bill_ids_for_mk(client, person_id)
    if not all_ids:
        logger.warning("No bills found. Check PersonID in config.py.")
        return []

    # ── Step 2: filter to target Knesset ────────────────────────────────
    bills = _filter_bills_by_knesset(client, all_ids, knesset_num)
    if not bills:
        logger.warning(f"No bills matched KnessetNum={knesset_num}.")
        return []

    # ── Step 3: status map (one call) ────────────────────────────────────
    status_map = _fetch_status_map(client)

    # ── Step 4: per-bill deep fetch ──────────────────────────────────────
    records: list[FullBillRecord] = []
    total = len(bills)

    for idx, bill in enumerate(bills, start=1):
        logger.info(f"[{idx}/{total}] BillID={bill.bill_id} — {bill.name[:70]}")

        # --- fetch all initiators and verify order ----------------------
        initiators = _all_initiators_for_bill(client, bill.bill_id)
        if not initiators:
            logger.warning(
                f"  BillID={bill.bill_id}: initiators list is empty — SKIPPING "
                f"(cannot confirm {config.MK_NAME} is first initiator)"
            )
            continue

        first_initiator = initiators[0]  # already sorted by ordinal
        if first_initiator.person_id != person_id:
            logger.info(
                f"  BillID={bill.bill_id}: first initiator is PersonID="
                f"{first_initiator.person_id}, not {person_id} — SKIPPING"
            )
            continue

        # --- resolve names -----------------------------------------------
        person_ids = list({ini.person_id for ini in initiators})
        name_map = _resolve_person_names(client, person_ids)
        first_name = name_map.get(person_id, config.MK_NAME)
        all_names = [
            name_map.get(ini.person_id, f"PersonID={ini.person_id}")
            for ini in initiators
        ]

        # --- documents and download --------------------------------------
        docs = _documents_for_bill(client, bill.bill_id)
        best = _pick_best_doc(docs)
        doc_url = best.file_path if best else None

        local_file: Optional[str] = None
        if doc_url:
            ext = Path(doc_url).suffix.lower() or ".pdf"
            dest = config.RAW_DIR / f"bill_{bill.bill_id}{ext}"
            if download_file(doc_url, dest):
                local_file = str(dest)

        # --- bill number (prefer PrivateNumber, fallback to Number) ------
        bill_number: Optional[str] = None
        if bill.private_number:
            bill_number = str(bill.private_number)
        elif bill.number:
            bill_number = str(bill.number)

        record = FullBillRecord(
            bill_id=bill.bill_id,
            knesset_num=bill.knesset_num,
            bill_name=bill.name,
            bill_number=bill_number,
            sub_type=bill.sub_type_desc,
            date=bill.publication_date,
            status_id=bill.status_id,
            status=status_map.get(bill.status_id, "לא נמצא") if bill.status_id else "לא נמצא",
            publication_series=bill.publication_series,
            summary_law=bill.summary_law,
            first_initiator=first_name,
            all_initiators=all_names,
            bill_url=BILL_PAGE_URL.format(bill_id=bill.bill_id),
            doc_url=doc_url,
            local_file=local_file,
        )
        records.append(record)
        logger.info(f"  ✓ Collected: {bill.name[:70]}")

    logger.info(
        f"\nFetch complete: {len(records)} bills collected "
        f"(of {total} matched in Knesset {knesset_num})."
    )
    return records
