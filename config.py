"""
config.py — Central configuration loaded from environment variables.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------
TELEGRAM_BOT_TOKEN: str = os.environ["TELEGRAM_BOT_TOKEN"]

# ---------------------------------------------------------------------------
# Gemini — optional; if absent, summaries fall back to extracted text
# ---------------------------------------------------------------------------
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL: str = "gemini-2.5-flash"
GEMINI_TEXT_LIMIT: int = 6000   # max chars sent to Gemini per bill

# ---------------------------------------------------------------------------
# Knesset OData (official public API — no auth required)
# ---------------------------------------------------------------------------
KNESSET_ODATA_BASE: str = "https://knesset.gov.il/Odata/ParliamentInfo.svc"

# Official name + PersonID as they appear in the Knesset DB.
# Verified via: GET /KNS_Person?$filter=PersonID eq 30868
# The official surname in the DB is "מישרקי" (with yod after mem).
MK_PERSON_ID: int = 30868
MK_NAME: str = "יונתן מישרקי"
TARGET_KNESSET: int = 25

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR: Path = Path(__file__).parent
DATA_DIR: Path = BASE_DIR / "data"
RAW_DIR:  Path = DATA_DIR / "raw"
META_DIR: Path = DATA_DIR / "metadata"
TEXT_DIR: Path = DATA_DIR / "text"
DB_DIR:   Path = DATA_DIR / "db"
LOG_DIR:  Path = DATA_DIR / "logs"
DB_PATH:  Path = DB_DIR / "bills.db"

# ---------------------------------------------------------------------------
# HTTP / retry settings
# ---------------------------------------------------------------------------
REQUEST_TIMEOUT: int   = 30
RETRY_ATTEMPTS: int    = 3
RETRY_DELAY: float     = 2.0    # base delay (multiplied by attempt number)
RATE_LIMIT_DELAY: float = 0.4   # polite pause between OData calls (seconds)
ODATA_PAGE_SIZE: int   = 100    # OData $top per page

# ---------------------------------------------------------------------------
# Bot behaviour
# ---------------------------------------------------------------------------
MAX_SEARCH_RESULTS: int = 3
