"""Runtime configuration (environment-driven). Prices are never configured here: they live in the database and
are entered by the firm in the Pricing Configuration screen."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PRICING_DATA_DIR", BASE_DIR.parent / "data" / "pricing")).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "pricing.db"
MAX_UPLOAD_BYTES = int(os.environ.get("PRICING_MAX_UPLOAD_MB", "25")) * 1024 * 1024
SESSION_HOURS = int(os.environ.get("PRICING_SESSION_HOURS", "12"))
LINK_DAYS = int(os.environ.get("PRICING_LINK_DAYS", "14"))   # lifetime of a client questionnaire link

for _d in (DATA_DIR, UPLOAD_DIR):
    _d.mkdir(parents=True, exist_ok=True)
