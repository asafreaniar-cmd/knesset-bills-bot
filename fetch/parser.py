"""
fetch/parser.py — Parse raw OData row dicts into typed Python dataclasses.
No network calls here; pure data transformation.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class BillData:
    bill_id: int
    knesset_num: int
    name: str
    sub_type_id: Optional[int]
    sub_type_desc: Optional[str]
    private_number: Optional[int]
    number: Optional[int]
    committee_id: Optional[int]
    status_id: Optional[int]
    publication_date: Optional[str]   # YYYY-MM-DD or None
    publication_series: Optional[str]
    summary_law: Optional[str]
    last_updated: Optional[str]


@dataclass
class InitiatorData:
    bill_initiator_id: int
    bill_id: int
    person_id: int
    is_initiator: bool
    ordinal: int
    person_name: str = "לא נמצא"


@dataclass
class DocumentData:
    document_bill_id: int
    bill_id: int
    group_type_id: Optional[int]
    group_type_desc: Optional[str]
    application_id: Optional[int]
    application_desc: Optional[str]
    file_path: Optional[str]


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def parse_bill(row: dict) -> BillData:
    return BillData(
        bill_id=int(row["BillID"]),
        knesset_num=int(row.get("KnessetNum") or 0),
        name=(row.get("Name") or "לא נמצא").strip(),
        sub_type_id=row.get("SubTypeID"),
        sub_type_desc=row.get("SubTypeDesc"),
        private_number=row.get("PrivateNumber"),
        number=row.get("Number"),
        committee_id=row.get("CommitteeID"),
        status_id=row.get("StatusID"),
        publication_date=_parse_date(row.get("PublicationDate")),
        publication_series=row.get("PublicationSeriesFirstCall"),
        summary_law=row.get("SummaryLaw"),
        last_updated=_parse_date(row.get("LastUpdatedDate")),
    )


def parse_initiator(row: dict) -> InitiatorData:
    return InitiatorData(
        bill_initiator_id=int(row["BillInitiatorID"]),
        bill_id=int(row["BillID"]),
        person_id=int(row["PersonID"]),
        is_initiator=bool(row.get("IsInitiator", True)),
        ordinal=int(row.get("Ordinal") or 0),
    )


def parse_document(row: dict) -> DocumentData:
    return DocumentData(
        document_bill_id=int(row["DocumentBillID"]),
        bill_id=int(row["BillID"]),
        group_type_id=row.get("GroupTypeID"),
        group_type_desc=row.get("GroupTypeDesc"),
        application_id=row.get("ApplicationID"),
        application_desc=row.get("ApplicationDesc"),
        file_path=row.get("FilePath"),
    )


# ---------------------------------------------------------------------------
# Date normalisation
# ---------------------------------------------------------------------------

def _parse_date(val) -> Optional[str]:
    """
    Normalise an OData date value to a YYYY-MM-DD string, or None.

    OData v3 can return dates in two formats:
      • ISO string: "2023-11-01T00:00:00" → "2023-11-01"
      • Legacy tick: "/Date(1698796800000)/" → "2023-11-01"
    """
    if val is None:
        return None
    val = str(val).strip()
    if not val:
        return None

    # Legacy /Date(ms)/ format
    if val.startswith("/Date("):
        try:
            ms = int(val[6 : val.index(")")])
            dt = datetime.datetime.fromtimestamp(ms / 1000, tz=datetime.timezone.utc)
            return dt.strftime("%Y-%m-%d")
        except (ValueError, IndexError):
            return None

    # ISO format — take YYYY-MM-DD part
    if len(val) >= 10:
        candidate = val[:10]
        try:
            datetime.date.fromisoformat(candidate)
            return candidate
        except ValueError:
            pass

    return None
