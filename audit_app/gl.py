"""General ledger for an engagement: chart of accounts, journal entries and the financial-manager dashboard.

Rules:
- An entry is saved as a draft and must balance (sum of debits = sum of credits) with at least two lines; each line
  carries a debit or a credit, never both.
- Posting is a separate, logged action. A posted entry's date, lines and amounts can no longer change (append-only);
  only its explanation and attachments can be added afterwards, and every change is in the audit trail.
- Every dashboard figure is computed from posted entries only. Nothing is estimated or filled in.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from . import db

ACCOUNT_TYPES = ("asset", "liability", "equity", "revenue", "expense")
SUBTYPES = ("cash", "receivable", "payable", "inventory", "vat_input", "vat_output")
BALANCE_TOLERANCE = 0.005

SCHEMA = """
CREATE TABLE IF NOT EXISTS gl_accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  engagement_id INTEGER NOT NULL REFERENCES engagements(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  name_ar TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('asset','liability','equity','revenue','expense')),
  subtype TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (engagement_id, code)
);
CREATE TABLE IF NOT EXISTS gl_journals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  engagement_id INTEGER NOT NULL REFERENCES engagements(id),
  number INTEGER NOT NULL,
  date TEXT NOT NULL,
  description TEXT NOT NULL,
  reference TEXT,
  source TEXT NOT NULL DEFAULT 'manual',
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','posted')),
  explanation TEXT,
  explanation_by TEXT,
  explanation_at TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  posted_by TEXT,
  posted_at TEXT,
  UNIQUE (engagement_id, number)
);
CREATE INDEX IF NOT EXISTS ix_glj_eng ON gl_journals(engagement_id, status, date);
CREATE TABLE IF NOT EXISTS gl_lines (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  journal_id INTEGER NOT NULL REFERENCES gl_journals(id),
  line_no INTEGER NOT NULL,
  account_code TEXT NOT NULL,
  description TEXT,
  debit REAL NOT NULL DEFAULT 0,
  credit REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_gll_j ON gl_lines(journal_id);
CREATE TABLE IF NOT EXISTS gl_attachments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  journal_id INTEGER NOT NULL REFERENCES gl_journals(id),
  original_name TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size INTEGER NOT NULL,
  mime TEXT NOT NULL,
  uploaded_by TEXT NOT NULL,
  uploaded_at TEXT NOT NULL
);
"""

# A starting chart the user loads on purpose (never loaded automatically). Codes and names can be extended later.
STANDARD_CHART = [
    ("1110", "Cash on hand", "الصندوق", "asset", "cash"),
    ("1120", "Cash at banks", "النقدية بالبنوك", "asset", "cash"),
    ("1210", "Accounts receivable", "ذمم العملاء", "asset", "receivable"),
    ("1310", "Inventory - goods", "المخزون - بضاعة", "asset", "inventory"),
    ("1410", "VAT input", "ضريبة القيمة المضافة - مدخلات", "asset", "vat_input"),
    ("1510", "Property and equipment", "الأصول الثابتة", "asset", None),
    ("1590", "Accumulated depreciation", "مجمع الإهلاك", "asset", None),
    ("2110", "Accounts payable", "ذمم الموردين", "liability", "payable"),
    ("2210", "VAT output", "ضريبة القيمة المضافة - مخرجات", "liability", "vat_output"),
    ("2310", "Accrued salaries", "رواتب مستحقة", "liability", None),
    ("2410", "End-of-service provision", "مخصص مكافأة نهاية الخدمة", "liability", None),
    ("3110", "Share capital", "رأس المال", "equity", None),
    ("3210", "Retained earnings", "الأرباح المبقاة", "equity", None),
    ("4110", "Sales revenue", "إيرادات المبيعات", "revenue", None),
    ("4210", "Other income", "إيرادات أخرى", "revenue", None),
    ("5110", "Cost of sales", "تكلفة المبيعات", "expense", None),
    ("5210", "Salaries and wages", "الرواتب والأجور", "expense", None),
    ("5310", "Rent", "الإيجار", "expense", None),
    ("5410", "Depreciation expense", "مصروف الإهلاك", "expense", None),
    ("5510", "General and administrative", "مصروفات عمومية وإدارية", "expense", None),
]


class GLError(ValueError):
    """A ledger rule was broken; the message is shown to the user."""


def init(c) -> None:
    c.executescript(SCHEMA)


# ------------------------------------------------------------------------------------------ accounts
def accounts(eid: int) -> list[dict]:
    return db.q("SELECT * FROM gl_accounts WHERE engagement_id=? ORDER BY code", (eid,))


def add_account(eid: int, code: str, name: str, name_ar: str, type_: str, subtype: str | None, user: str) -> int:
    code, name, name_ar = code.strip(), name.strip(), name_ar.strip()
    if not code or not name or not name_ar:
        raise GLError("Account code, English name and Arabic name are required")
    if type_ not in ACCOUNT_TYPES:
        raise GLError(f"Account type must be one of {', '.join(ACCOUNT_TYPES)}")
    if subtype is not None and subtype not in SUBTYPES:
        raise GLError(f"Account subtype must be one of {', '.join(SUBTYPES)}")
    if db.q1("SELECT 1 FROM gl_accounts WHERE engagement_id=? AND code=?", (eid, code)):
        raise GLError(f"Account {code} already exists")
    with db.tx() as c:
        cur = c.execute("INSERT INTO gl_accounts(engagement_id,code,name,name_ar,type,subtype,created_by,created_at) "
                        "VALUES (?,?,?,?,?,?,?,?)", (eid, code, name, name_ar, type_, subtype, user, db.now()))
        db.log(user, eid, "gl_account", cur.lastrowid, "create", new={"code": code, "name": name, "type": type_}, c=c)
        return cur.lastrowid


def load_standard_chart(eid: int, user: str) -> int:
    """Add the standard accounts that are not there yet. Returns how many were added; existing ones are untouched."""
    have = {a["code"] for a in accounts(eid)}
    added = 0
    with db.tx() as c:
        for code, name, name_ar, type_, subtype in STANDARD_CHART:
            if code in have:
                continue
            c.execute("INSERT INTO gl_accounts(engagement_id,code,name,name_ar,type,subtype,created_by,created_at) "
                      "VALUES (?,?,?,?,?,?,?,?)", (eid, code, name, name_ar, type_, subtype, user, db.now()))
            added += 1
        db.log(user, eid, "gl_account", None, "load_standard_chart", new={"added": added}, c=c)
    return added


# ------------------------------------------------------------------------------------------ journals
def _clean_lines(eid: int, lines: list[dict]) -> list[dict]:
    if len(lines) < 2:
        raise GLError("A journal entry needs at least two lines")
    codes = {a["code"] for a in accounts(eid)}
    out = []
    for i, ln in enumerate(lines, start=1):
        code = str(ln.get("account_code") or "").strip()
        if code not in codes:
            raise GLError(f"Line {i}: account '{code}' is not in the chart of accounts")
        debit = round(float(ln.get("debit") or 0), 2)
        credit = round(float(ln.get("credit") or 0), 2)
        if debit < 0 or credit < 0:
            raise GLError(f"Line {i}: amounts cannot be negative")
        if (debit > 0) == (credit > 0):
            raise GLError(f"Line {i}: enter either a debit or a credit")
        desc = (ln.get("description") or "").strip() or None
        out.append({"line_no": i, "account_code": code, "description": desc, "debit": debit, "credit": credit})
    td, tc = sum(x["debit"] for x in out), sum(x["credit"] for x in out)
    if abs(td - tc) > BALANCE_TOLERANCE:
        raise GLError(f"Entry is not balanced: debits {td:,.2f} ≠ credits {tc:,.2f} (difference {td - tc:,.2f})")
    return out


def create_journal(eid: int, d: date, description: str, reference: str | None, lines: list[dict], user: str) -> int:
    description = description.strip()
    if not description:
        raise GLError("A description is required")
    clean = _clean_lines(eid, lines)
    with db.tx() as c:
        nxt = c.execute("SELECT COALESCE(MAX(number),0)+1 FROM gl_journals WHERE engagement_id=?", (eid,)).fetchone()[0]
        cur = c.execute("INSERT INTO gl_journals(engagement_id,number,date,description,reference,source,status,created_by,created_at) "
                        "VALUES (?,?,?,?,?,'manual','draft',?,?)",
                        (eid, nxt, d.isoformat(), description, (reference or "").strip() or None, user, db.now()))
        jid = cur.lastrowid
        c.executemany("INSERT INTO gl_lines(journal_id,line_no,account_code,description,debit,credit) VALUES (?,?,?,?,?,?)",
                      [(jid, x["line_no"], x["account_code"], x["description"], x["debit"], x["credit"]) for x in clean])
        db.log(user, eid, "journal", jid, "create", new={"number": nxt, "date": d.isoformat(), "lines": clean}, c=c)
    return jid


def get_journal(jid: int) -> dict | None:
    j = db.q1("SELECT * FROM gl_journals WHERE id=?", (jid,))
    if not j:
        return None
    j["lines"] = db.q("SELECT l.*, a.name AS account_name, a.name_ar AS account_name_ar FROM gl_lines l "
                      "JOIN gl_journals jj ON jj.id=l.journal_id "
                      "LEFT JOIN gl_accounts a ON a.engagement_id=jj.engagement_id AND a.code=l.account_code "
                      "WHERE l.journal_id=? ORDER BY l.line_no", (jid,))
    j["total_debit"] = round(sum(x["debit"] for x in j["lines"]), 2)
    j["total_credit"] = round(sum(x["credit"] for x in j["lines"]), 2)
    j["attachments"] = db.q("SELECT id,original_name,size,mime,sha256,uploaded_by,uploaded_at FROM gl_attachments "
                            "WHERE journal_id=? ORDER BY id", (jid,))
    j["preparers"] = preparers(jid)
    return j


def list_journals(eid: int) -> list[dict]:
    return db.q("SELECT j.id,j.number,j.date,j.description,j.reference,j.status,j.created_by,j.posted_at, "
                "(SELECT ROUND(SUM(debit),2) FROM gl_lines WHERE journal_id=j.id) AS total "
                "FROM gl_journals j WHERE engagement_id=? ORDER BY j.date DESC, j.number DESC", (eid,))


def update_draft(jid: int, d: date, description: str, reference: str | None, lines: list[dict], user: str) -> None:
    j = db.q1("SELECT * FROM gl_journals WHERE id=?", (jid,))
    if j["status"] != "draft":
        raise GLError("A posted entry cannot be changed")
    if not description.strip():
        raise GLError("A description is required")
    clean = _clean_lines(j["engagement_id"], lines)
    old = get_journal(jid)
    with db.tx() as c:
        c.execute("UPDATE gl_journals SET date=?, description=?, reference=? WHERE id=?",
                  (d.isoformat(), description.strip(), (reference or "").strip() or None, jid))
        c.execute("DELETE FROM gl_lines WHERE journal_id=?", (jid,))
        c.executemany("INSERT INTO gl_lines(journal_id,line_no,account_code,description,debit,credit) VALUES (?,?,?,?,?,?)",
                      [(jid, x["line_no"], x["account_code"], x["description"], x["debit"], x["credit"]) for x in clean])
        db.log(user, j["engagement_id"], "journal", jid, "update_draft",
               old={"date": old["date"], "lines": [{k: x[k] for k in ("account_code", "debit", "credit")} for x in old["lines"]]},
               new={"date": d.isoformat(), "lines": clean}, c=c)


SOD_MESSAGE = "Segregation of duties: you prepared or changed this entry, so another user must post it"


def preparers(jid: int) -> list[str]:
    """Users who created the entry or changed its draft. None of them may post it (maker-checker)."""
    j = db.q1("SELECT created_by FROM gl_journals WHERE id=?", (jid,))
    if not j:
        return []
    rows = db.q("SELECT DISTINCT user FROM audit_log WHERE entity='journal' AND entity_id=? AND action='update_draft'", (jid,))
    return sorted({j["created_by"], *(r["user"] for r in rows)})


def post_journal(jid: int, user: str) -> None:
    j = get_journal(jid)
    if j["status"] != "draft":
        raise GLError("Entry is already posted")
    if user in j["preparers"]:
        raise GLError(SOD_MESSAGE)
    _clean_lines(j["engagement_id"], [dict(x) for x in j["lines"]])   # re-check balance and accounts at posting time
    with db.tx() as c:
        c.execute("UPDATE gl_journals SET status='posted', posted_by=?, posted_at=? WHERE id=? AND status='draft'",
                  (user, db.now(), jid))
        db.log(user, j["engagement_id"], "journal", jid, "post", field="status", old="draft", new="posted", c=c)


def set_explanation(jid: int, text: str, user: str) -> None:
    j = db.q1("SELECT * FROM gl_journals WHERE id=?", (jid,))
    text = text.strip()
    with db.tx() as c:
        c.execute("UPDATE gl_journals SET explanation=?, explanation_by=?, explanation_at=? WHERE id=?",
                  (text or None, user, db.now(), jid))
        db.log(user, j["engagement_id"], "journal", jid, "explanation", field="explanation", old=j["explanation"], new=text or None, c=c)


# ----------------------------------------------------------------------------------------- dashboard
def dashboard(eid: int, start: date, end: date) -> dict:
    """Figures from posted entries only. Period figures use start..end; balances are cumulative up to end."""
    if start > end:
        raise GLError("The start date is after the end date")
    s, e = start.isoformat(), end.isoformat()
    accts = {a["code"]: a for a in accounts(eid)}
    rows = db.q("SELECT j.id, j.date, l.account_code, l.debit, l.credit FROM gl_lines l "
                "JOIN gl_journals j ON j.id=l.journal_id WHERE j.engagement_id=? AND j.status='posted' AND j.date<=?",
                (eid, e))
    revenue = expenses = 0.0
    by_expense: dict[str, float] = defaultdict(float)
    monthly: dict[str, dict] = defaultdict(lambda: {"revenue": 0.0, "expenses": 0.0})
    bal: dict[str, float] = defaultdict(float)   # cumulative, by subtype, debit-positive
    period_ids = set()
    for r in rows:
        a = accts.get(r["account_code"])
        if not a:
            continue
        net_dr = r["debit"] - r["credit"]
        if a["subtype"]:
            bal[a["subtype"]] += net_dr
        if r["date"] < s:
            continue
        period_ids.add(r["id"])
        m = r["date"][:7]
        if a["type"] == "revenue":
            revenue -= net_dr
            monthly[m]["revenue"] -= net_dr
        elif a["type"] == "expense":
            expenses += net_dr
            by_expense[a["code"]] += net_dr
            monthly[m]["expenses"] += net_dr
    net = revenue - expenses
    r2 = lambda v: round(v + 0.0, 2)  # noqa: E731  (+0.0 turns -0.0 into 0.0)
    return {
        "from": s, "to": e, "basis": "posted entries only", "currency": "SAR",
        "revenue": r2(revenue), "expenses": r2(expenses), "net_profit": r2(net),
        "margin": None if abs(revenue) < BALANCE_TOLERANCE else round(net / revenue, 4),
        "posted_entries": len(period_ids),
        "cash": r2(bal["cash"]), "receivables": r2(bal["receivable"]), "payables": r2(-bal["payable"]),
        "vat_payable": r2(-bal["vat_output"] - bal["vat_input"]),
        "expenses_by_account": sorted(({"code": c, "name": accts[c]["name"], "name_ar": accts[c]["name_ar"], "amount": r2(v)}
                                       for c, v in by_expense.items() if abs(v) >= BALANCE_TOLERANCE),
                                      key=lambda x: -x["amount"]),
        "monthly": [{"month": m, "revenue": r2(v["revenue"]), "expenses": r2(v["expenses"])} for m, v in sorted(monthly.items())],
        "drafts": db.q1("SELECT COUNT(*) n FROM gl_journals WHERE engagement_id=? AND status='draft'", (eid,))["n"],
    }
