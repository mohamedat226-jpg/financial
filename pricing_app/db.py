"""SQLite persistence for the client onboarding, assessment and pricing system."""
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
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, full_name TEXT NOT NULL,
  password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('admin','manager','accountant','sales')),
  active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS user_permissions (
  role TEXT NOT NULL, permission TEXT NOT NULL, allowed INTEGER NOT NULL, PRIMARY KEY (role, permission));

CREATE TABLE IF NOT EXISTS business_activities (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name_en TEXT NOT NULL UNIQUE, name_ar TEXT NOT NULL UNIQUE,
  active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS clients (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, name_key TEXT NOT NULL, cr_number TEXT, vat_number TEXT,
  incorporation_date TEXT, legal_type TEXT, activity_id INTEGER REFERENCES business_activities(id),
  activity_detail TEXT, website TEXT, address TEXT, fiscal_year_end TEXT, branches INTEGER, locations INTEGER,
  annual_revenue TEXT, status TEXT NOT NULL DEFAULT 'lead', created_by INTEGER NOT NULL REFERENCES users(id),
  assigned_to INTEGER REFERENCES users(id), deleted_at TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS ux_client_cr ON clients(cr_number) WHERE cr_number IS NOT NULL AND deleted_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_client_name ON clients(name_key) WHERE deleted_at IS NULL;
CREATE TABLE IF NOT EXISTS client_contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id), name TEXT NOT NULL,
  position TEXT, email TEXT, mobile TEXT, is_primary INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS ux_primary_contact ON client_contacts(client_id) WHERE is_primary=1;
CREATE TABLE IF NOT EXISTS client_status_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id), old_status TEXT,
  new_status TEXT NOT NULL, note TEXT, user TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS client_activity (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id),
  kind TEXT NOT NULL CHECK (kind IN ('note','call','email','meeting','whatsapp','other')),
  text TEXT NOT NULL, occurred_on TEXT NOT NULL, user TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS questionnaire_links (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id), token_hash TEXT NOT NULL UNIQUE,
  created_by TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, revoked_at TEXT, submitted_at TEXT);

CREATE TABLE IF NOT EXISTS kyc_responses (
  client_id INTEGER NOT NULL REFERENCES clients(id), question TEXT NOT NULL, value TEXT NOT NULL,
  updated_by TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (client_id, question));
CREATE TABLE IF NOT EXISTS bank_accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id), bank_name TEXT NOT NULL,
  account_masked TEXT, currency TEXT NOT NULL, incoming INTEGER, outgoing INTEGER);
CREATE TABLE IF NOT EXISTS client_services (
  client_id INTEGER NOT NULL REFERENCES clients(id), service_code TEXT NOT NULL REFERENCES services(code),
  required INTEGER NOT NULL DEFAULT 0, frequency TEXT NOT NULL, responsibility TEXT, extra_work TEXT,
  PRIMARY KEY (client_id, service_code));
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id), doc_type TEXT NOT NULL,
  original_name TEXT, stored_path TEXT, sha256 TEXT, size INTEGER, waived_reason TEXT,
  uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL, deleted_at TEXT);

CREATE TABLE IF NOT EXISTS services (
  code TEXT PRIMARY KEY, sort INTEGER NOT NULL, name_en TEXT NOT NULL, name_ar TEXT NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('recurring','compliance','one_time')), default_frequency TEXT NOT NULL,
  onetime_bucket TEXT, fee TEXT, fixed_hours TEXT);
CREATE TABLE IF NOT EXISTS pricing_config (
  key TEXT PRIMARY KEY, value TEXT, updated_by TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS pricing_drivers (
  code TEXT PRIMARY KEY, method TEXT NOT NULL DEFAULT 'graduated' CHECK (method IN ('graduated','volume')),
  unit_size INTEGER NOT NULL DEFAULT 1 CHECK (unit_size > 0), minutes_per_unit TEXT);
CREATE TABLE IF NOT EXISTS pricing_tiers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, driver TEXT NOT NULL REFERENCES pricing_drivers(code), from_qty INTEGER NOT NULL,
  to_qty INTEGER, rate TEXT NOT NULL, UNIQUE (driver, from_qty));
CREATE TABLE IF NOT EXISTS complexity_factors (
  id INTEGER PRIMARY KEY AUTOINCREMENT, metric TEXT NOT NULL, min_value INTEGER NOT NULL, points INTEGER NOT NULL,
  UNIQUE (metric, min_value));
CREATE TABLE IF NOT EXISTS complexity_levels (
  level TEXT PRIMARY KEY, sort INTEGER NOT NULL, min_score INTEGER NOT NULL, price_multiplier TEXT,
  hours_multiplier TEXT NOT NULL DEFAULT '1');

CREATE TABLE IF NOT EXISTS assessments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id), version INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('preliminary','completed','reviewed')), inputs TEXT NOT NULL,
  result TEXT NOT NULL, level TEXT, score INTEGER, hours TEXT, completeness INTEGER,
  confidence INTEGER, adjust_hours TEXT, adjust_reason TEXT, review_note TEXT, created_by TEXT NOT NULL,
  created_at TEXT NOT NULL, completed_by TEXT, completed_at TEXT, reviewed_by TEXT, reviewed_at TEXT,
  UNIQUE (client_id, version));
CREATE TABLE IF NOT EXISTS transaction_volumes (
  assessment_id INTEGER NOT NULL REFERENCES assessments(id), driver TEXT NOT NULL, volume TEXT, note_en TEXT, note_ar TEXT,
  override TEXT, override_reason TEXT, override_by TEXT, PRIMARY KEY (assessment_id, driver));
CREATE TABLE IF NOT EXISTS estimated_workload (
  id INTEGER PRIMARY KEY AUTOINCREMENT, assessment_id INTEGER NOT NULL REFERENCES assessments(id), kind TEXT NOT NULL,
  code TEXT NOT NULL, volume TEXT, minutes_per_unit TEXT, hours TEXT);

CREATE TABLE IF NOT EXISTS quotations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL UNIQUE, client_id INTEGER NOT NULL REFERENCES clients(id),
  assessment_id INTEGER NOT NULL REFERENCES assessments(id), status TEXT NOT NULL CHECK (status IN
  ('draft','pending_approval','approved','sent','accepted','rejected','superseded')),
  quote_date TEXT NOT NULL, valid_until TEXT NOT NULL, contract_months INTEGER NOT NULL, language TEXT NOT NULL,
  payment_terms_en TEXT, payment_terms_ar TEXT, notes_en TEXT, notes_ar TEXT, discount_pct TEXT NOT NULL,
  snapshot TEXT NOT NULL, monthly_fee TEXT NOT NULL, monthly_total TEXT NOT NULL, one_time_total TEXT NOT NULL,
  contract_total TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL, submitted_by TEXT, submitted_at TEXT,
  approved_by TEXT, approved_at TEXT, sent_at TEXT, decided_at TEXT, decision_note TEXT);
CREATE TABLE IF NOT EXISTS quotation_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, quotation_id INTEGER NOT NULL REFERENCES quotations(id), sort INTEGER NOT NULL,
  section TEXT NOT NULL, code TEXT NOT NULL, name_en TEXT NOT NULL, name_ar TEXT NOT NULL, volume TEXT NOT NULL,
  unit_size INTEGER NOT NULL, unit_rate TEXT NOT NULL, amount TEXT NOT NULL, explain_en TEXT, explain_ar TEXT,
  reviewed_by TEXT, reviewed_at TEXT);
CREATE TABLE IF NOT EXISTS contracts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL REFERENCES clients(id),
  quotation_id INTEGER NOT NULL UNIQUE REFERENCES quotations(id), agreed_monthly_fee TEXT NOT NULL, signed_on TEXT NOT NULL,
  start_date TEXT NOT NULL, months INTEGER NOT NULL, status TEXT NOT NULL CHECK (status IN ('signed','replaced','ended')),
  created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS ux_contract_live ON contracts(client_id) WHERE status='signed';

CREATE TABLE IF NOT EXISTS audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user TEXT NOT NULL, client_id INTEGER, entity TEXT NOT NULL,
  entity_id TEXT, action TEXT NOT NULL, field TEXT, old_value TEXT, new_value TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS ix_audit_client ON audit_logs(client_id);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_logs BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_logs BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _connect() -> sqlite3.Connection:
    c = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        c = _local.conn = _connect()
    return c


def init() -> None:
    from . import catalog
    c = _connect()
    c.executescript(SCHEMA)
    catalog.seed(c)
    c.commit()
    c.close()


@contextmanager
def tx():
    """Serialised write transaction. Nested use joins the outer transaction."""
    with _write_lock:
        c = conn()
        if getattr(_local, "depth", 0):
            yield c
            return
        _local.depth = 1
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            _local.depth = 0


def q(sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, tuple(params)).fetchall()]


def q1(sql: str, params: Iterable[Any] = ()) -> dict | None:
    r = conn().execute(sql, tuple(params)).fetchone()
    return dict(r) if r else None


def dump(v) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


def load(v, default=None):
    return default if v in (None, "") else json.loads(v)


def log(user: str, entity: str, entity_id, action: str, *, client_id: int | None = None, field: str | None = None,
        old=None, new=None, note: str | None = None) -> None:
    with tx() as c:
        c.execute("INSERT INTO audit_logs(ts,user,client_id,entity,entity_id,action,field,old_value,new_value,note) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (now(), user, client_id, entity, None if entity_id is None else str(entity_id), action, field,
                   None if old is None else dump(old), None if new is None else dump(new), note))
