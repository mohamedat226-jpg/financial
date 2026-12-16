"""SQLite persistence for the ERP. One database holds one company's books. Every change is written to audit_log."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterable

from . import config

_local = threading.local()
_write_lock = threading.RLock()

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  full_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin','financial_manager','accountant','viewer')),
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS company (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  name TEXT,
  name_ar TEXT,
  vat_number TEXT,
  cr_number TEXT,
  city TEXT,
  fy_start TEXT,
  fy_end TEXT,
  currency TEXT NOT NULL DEFAULT 'SAR',
  updated_by TEXT,
  updated_at TEXT
);
INSERT OR IGNORE INTO company(id) VALUES (1);
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  name_ar TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('asset','liability','equity','revenue','expense')),
  subtype TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  number INTEGER UNIQUE NOT NULL,
  date TEXT NOT NULL,
  description TEXT NOT NULL,
  reference TEXT,
  source TEXT NOT NULL DEFAULT 'manual',
  reverses_id INTEGER REFERENCES journals(id),
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','posted')),
  explanation TEXT,
  explanation_by TEXT,
  explanation_at TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  posted_by TEXT,
  posted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_j_status ON journals(status, date);
CREATE TABLE IF NOT EXISTS journal_lines (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  journal_id INTEGER NOT NULL REFERENCES journals(id),
  line_no INTEGER NOT NULL,
  account_code TEXT NOT NULL REFERENCES accounts(code),
  description TEXT,
  debit REAL NOT NULL DEFAULT 0,
  credit REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_jl_j ON journal_lines(journal_id);
CREATE INDEX IF NOT EXISTS ix_jl_a ON journal_lines(account_code);
CREATE TABLE IF NOT EXISTS attachments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  journal_id INTEGER NOT NULL REFERENCES journals(id),
  original_name TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size INTEGER NOT NULL,
  mime TEXT NOT NULL,
  uploaded_by TEXT NOT NULL,
  uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS parties (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK (kind IN ('customer','supplier')),
  name TEXT NOT NULL,
  name_ar TEXT NOT NULL,
  vat_number TEXT,
  cr_number TEXT,
  city TEXT,
  address TEXT,
  phone TEXT,
  email TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invoices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_type TEXT NOT NULL CHECK (doc_type IN ('sales','sales_credit','purchase','purchase_credit')),
  number INTEGER,
  party_id INTEGER NOT NULL REFERENCES parties(id),
  date TEXT NOT NULL,
  due_date TEXT NOT NULL,
  supplier_ref TEXT,
  original_id INTEGER REFERENCES invoices(id),
  notes TEXT,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','posted')),
  subtotal REAL NOT NULL,
  vat REAL NOT NULL,
  total REAL NOT NULL,
  journal_id INTEGER REFERENCES journals(id),
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  posted_by TEXT,
  posted_at TEXT,
  UNIQUE (doc_type, number)
);
CREATE INDEX IF NOT EXISTS ix_inv_party ON invoices(party_id, status);
CREATE TABLE IF NOT EXISTS invoice_lines (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  invoice_id INTEGER NOT NULL REFERENCES invoices(id),
  line_no INTEGER NOT NULL,
  description TEXT NOT NULL,
  quantity REAL NOT NULL,
  unit_price REAL NOT NULL,
  account_code TEXT NOT NULL REFERENCES accounts(code),
  vat_category TEXT NOT NULL CHECK (vat_category IN ('S','Z','E')),
  vat_rate REAL NOT NULL,
  net REAL NOT NULL,
  vat REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK (kind IN ('receipt','payment')),
  number INTEGER,
  party_id INTEGER NOT NULL REFERENCES parties(id),
  date TEXT NOT NULL,
  amount REAL NOT NULL,
  cash_account TEXT NOT NULL REFERENCES accounts(code),
  reference TEXT,
  notes TEXT,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','posted')),
  journal_id INTEGER REFERENCES journals(id),
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  posted_by TEXT,
  posted_at TEXT,
  void_date TEXT,
  void_reason TEXT,
  void_requested_by TEXT,
  void_requested_at TEXT,
  void_journal_id INTEGER REFERENCES journals(id),
  voided_by TEXT,
  voided_at TEXT,
  UNIQUE (kind, number)
);
CREATE TABLE IF NOT EXISTS allocations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  payment_id INTEGER NOT NULL REFERENCES payments(id),
  invoice_id INTEGER NOT NULL REFERENCES invoices(id),
  amount REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_alloc_inv ON allocations(invoice_id);
CREATE TABLE IF NOT EXISTS fiscal_closes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fy_start TEXT NOT NULL,
  fy_end TEXT NOT NULL,
  equity_account TEXT NOT NULL REFERENCES accounts(code),
  status TEXT NOT NULL CHECK (status IN ('requested','closed','cancelled')),
  net_profit REAL,
  journal_id INTEGER REFERENCES journals(id),
  requested_by TEXT NOT NULL,
  requested_at TEXT NOT NULL,
  approved_by TEXT,
  approved_at TEXT,
  cancelled_by TEXT,
  cancelled_at TEXT
);
CREATE TABLE IF NOT EXISTS fixed_assets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  name_ar TEXT NOT NULL,
  asset_account TEXT NOT NULL REFERENCES accounts(code),
  accum_account TEXT NOT NULL REFERENCES accounts(code),
  expense_account TEXT NOT NULL REFERENCES accounts(code),
  acquired_on TEXT NOT NULL,
  in_service TEXT NOT NULL,
  cost REAL NOT NULL,
  residual REAL NOT NULL DEFAULT 0,
  life_months INTEGER NOT NULL,
  opening_dep REAL NOT NULL DEFAULT 0,
  reference TEXT,
  notes TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disposed')),
  disposal_date TEXT,
  disposal_proceeds REAL,
  disposal_vat_category TEXT,
  disposal_account TEXT REFERENCES accounts(code),
  gain_account TEXT REFERENCES accounts(code),
  loss_account TEXT REFERENCES accounts(code),
  disposal_reason TEXT,
  disposal_requested_by TEXT,
  disposal_requested_at TEXT,
  disposal_journal_id INTEGER REFERENCES journals(id),
  disposal_catchup REAL,
  disposal_gain REAL,
  disposal_vat REAL,
  disposed_by TEXT,
  disposed_at TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_by TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS depreciation_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_date TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('requested','posted','cancelled')),
  total REAL,
  journal_id INTEGER REFERENCES journals(id),
  requested_by TEXT NOT NULL,
  requested_at TEXT NOT NULL,
  posted_by TEXT,
  posted_at TEXT,
  cancelled_by TEXT,
  cancelled_at TEXT
);
CREATE TABLE IF NOT EXISTS depreciation_lines (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES depreciation_runs(id),
  asset_id INTEGER NOT NULL REFERENCES fixed_assets(id),
  amount REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_dl_asset ON depreciation_lines(asset_id);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  user TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id INTEGER,
  action TEXT NOT NULL,
  field TEXT,
  old_value TEXT,
  new_value TEXT,
  note TEXT
);
CREATE INDEX IF NOT EXISTS ix_log_entity ON audit_log(entity, entity_id);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    c = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "path", None) != config.DB_PATH:   # reconnect if the database path was changed (tests)
        if c is not None:
            c.close()
        c = _connect()
        _local.conn, _local.path = c, config.DB_PATH
    return c


def init() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    c = _connect()
    c.executescript(SCHEMA)
    _add_columns(c)
    c.commit()
    c.close()


# columns added after a table was first created: CREATE TABLE IF NOT EXISTS does not add them to an existing database
ADDED_COLUMNS = {"payments": ("void_date TEXT", "void_reason TEXT", "void_requested_by TEXT", "void_requested_at TEXT",
                              "void_journal_id INTEGER REFERENCES journals(id)", "voided_by TEXT", "voided_at TEXT"),
                 "company": ("opening_none INTEGER NOT NULL DEFAULT 0", "opening_none_by TEXT", "opening_none_at TEXT")}


def _add_columns(c: sqlite3.Connection) -> None:
    for table, cols in ADDED_COLUMNS.items():
        have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        if not have:                    # the table does not exist (yet): CREATE TABLE gives it every column
            continue
        for col in cols:
            if col.split()[0] not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col}")


@contextmanager
def tx():
    with _write_lock:
        c = conn()
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise


def q(sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, tuple(params)).fetchall()]


def q1(sql: str, params: Iterable[Any] = ()) -> dict | None:
    r = conn().execute(sql, tuple(params)).fetchone()
    return dict(r) if r else None


def jdump(v) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


def log(user: str, entity: str, entity_id: int | None, action: str, field: str | None = None, old=None, new=None,
        note: str | None = None, c: sqlite3.Connection | None = None) -> None:
    sql = "INSERT INTO audit_log(ts,user,entity,entity_id,action,field,old_value,new_value,note) VALUES (?,?,?,?,?,?,?,?,?)"
    args = (now(), user, entity, entity_id, action, field, None if old is None else jdump(old),
            None if new is None else jdump(new), note)
    if c is not None:
        c.execute(sql, args)
    else:
        with tx() as cc:
            cc.execute(sql, args)
