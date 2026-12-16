"""Runtime configuration (environment-driven). Separate from the audit app: its own data folder and database."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("ERP_DATA_DIR", BASE_DIR.parent / "data" / "erp")).resolve()
UPLOAD_DIR = DATA_DIR / "attachments"
DB_PATH = DATA_DIR / "erp.db"

MAX_ATTACHMENT_BYTES = int(os.environ.get("ERP_MAX_ATTACHMENT_MB", "15")) * 1024 * 1024
SESSION_HOURS = int(os.environ.get("ERP_SESSION_HOURS", "12"))
