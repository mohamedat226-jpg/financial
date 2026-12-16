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
    if c is None:
        c = _connect()
        _local.conn = c
    return c


def init() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    c = _connect()
    c.executescript(SCHEMA)
    c.commit()
    c.close()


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
