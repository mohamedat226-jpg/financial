"""General ledger: chart of accounts, journal entries and the financial reports built from them.

Rules:
- An entry is saved as a draft and must balance (sum of debits = sum of credits) with at least two lines; each line
  carries a debit or a credit, never both, and only accounts in the chart can be used.
- Posting is a separate, logged action by a different user (maker-checker): whoever created the entry or changed its
  draft can never post it.
- A posted entry's date, lines and amounts never change. It is corrected by a reversing entry, which is itself a draft
  that must be posted. Only an explanation and attachments can be added to a posted entry.
- Every report and dashboard figure comes from posted entries only. Nothing is estimated or filled in.
- There are no year-end closing entries yet: profit of earlier years is shown on the balance sheet as
  "accumulated profit not yet closed" rather than being moved into retained earnings.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from . import db

ACCOUNT_TYPES = ("asset", "liability", "equity", "revenue", "expense")
SUBTYPES = ("cash", "receivable", "payable", "inventory", "vat_input", "vat_output", "cost_of_sales", "opening")
DEBIT_NORMAL = ("asset", "expense")
TOL = 0.005
SOD_MESSAGE = "Segregation of duties: you prepared or changed this entry, so another user must post it"

# A starting chart the user loads on purpose (never loaded automatically).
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
    ("3900", "Opening balance clearing", "حساب وسيط للأرصدة الافتتاحية", "equity", "opening"),
    ("4110", "Sales revenue", "إيرادات المبيعات", "revenue", None),
    ("4210", "Other income", "إيرادات أخرى", "revenue", None),
    ("4310", "Gain on disposal of assets", "أرباح استبعاد الأصول", "revenue", None),
    ("5110", "Cost of sales", "تكلفة المبيعات", "expense", "cost_of_sales"),
    ("5210", "Salaries and wages", "الرواتب والأجور", "expense", None),
    ("5310", "Rent", "الإيجار", "expense", None),
    ("5410", "Depreciation expense", "مصروف الإهلاك", "expense", None),
    ("5510", "General and administrative", "مصروفات عمومية وإدارية", "expense", None),
    ("5710", "Loss on disposal of assets", "خسائر استبعاد الأصول", "expense", None),
]


class LedgerError(ValueError):
    """A ledger rule was broken; the message is shown to the user."""


def r2(v: float) -> float:
    return round(v + 0.0, 2) + 0.0   # +0.0 turns -0.0 into 0.0


# ------------------------------------------------------------------------------------------ accounts
def accounts() -> list[dict]:
    return db.q("SELECT * FROM accounts ORDER BY code")


def account(code: str) -> dict | None:
    return db.q1("SELECT * FROM accounts WHERE code=?", (code,))


def add_account(code: str, name: str, name_ar: str, type_: str, subtype: str | None, user: str) -> int:
    code, name, name_ar = code.strip(), name.strip(), name_ar.strip()
    if not code or not name or not name_ar:
        raise LedgerError("Account code, English name and Arabic name are required")
    if not code.isdigit():
        raise LedgerError("Account code must contain digits only")
    if type_ not in ACCOUNT_TYPES:
        raise LedgerError(f"Account type must be one of {', '.join(ACCOUNT_TYPES)}")
    if subtype is not None and subtype not in SUBTYPES:
        raise LedgerError(f"Account subtype must be one of {', '.join(SUBTYPES)}")
    if subtype == "opening" and type_ != "equity":
        raise LedgerError("The opening balance clearing account must be an equity account")
    if account(code):
        raise LedgerError(f"Account {code} already exists")
    with db.tx() as c:
        cur = c.execute("INSERT INTO accounts(code,name,name_ar,type,subtype,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
                        (code, name, name_ar, type_, subtype, user, db.now()))
        db.log(user, "account", cur.lastrowid, "create", new={"code": code, "name": name, "type": type_, "subtype": subtype}, c=c)
        return cur.lastrowid


def load_standard_chart(user: str) -> int:
    """Add the standard accounts that are not there yet. Returns how many were added; existing ones are untouched."""
    have = {a["code"] for a in accounts()}
    added = 0
    with db.tx() as c:
        for code, name, name_ar, type_, subtype in STANDARD_CHART:
            if code in have:
                continue
            c.execute("INSERT INTO accounts(code,name,name_ar,type,subtype,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
                      (code, name, name_ar, type_, subtype, user, db.now()))
            added += 1
        db.log(user, "account", None, "load_standard_chart", new={"added": added}, c=c)
    return added


# ------------------------------------------------------------------------------------------ journals
def _clean_lines(lines: list[dict]) -> list[dict]:
    if len(lines) < 2:
        raise LedgerError("A journal entry needs at least two lines")
    codes = {a["code"] for a in accounts()}
    out = []
    for i, ln in enumerate(lines, start=1):
        code = str(ln.get("account_code") or "").strip()
        if code not in codes:
            raise LedgerError(f"Line {i}: account '{code}' is not in the chart of accounts")
        debit = round(float(ln.get("debit") or 0), 2)
        credit = round(float(ln.get("credit") or 0), 2)
        if debit < 0 or credit < 0:
            raise LedgerError(f"Line {i}: amounts cannot be negative")
        if (debit > 0) == (credit > 0):
            raise LedgerError(f"Line {i}: enter either a debit or a credit")
        desc = (ln.get("description") or "").strip() or None
        out.append({"line_no": i, "account_code": code, "description": desc, "debit": debit, "credit": credit})
    td, tc = sum(x["debit"] for x in out), sum(x["credit"] for x in out)
    if abs(td - tc) > TOL:
        raise LedgerError(f"Entry is not balanced: debits {td:,.2f} ≠ credits {tc:,.2f} (difference {td - tc:,.2f})")
    return out


def _insert_lines(c, jid: int, clean: list[dict]) -> None:
    c.executemany("INSERT INTO journal_lines(journal_id,line_no,account_code,description,debit,credit) VALUES (?,?,?,?,?,?)",
                  [(jid, x["line_no"], x["account_code"], x["description"], x["debit"], x["credit"]) for x in clean])


def locked_until() -> str | None:
    """Last day of the latest closed financial year: nothing may be dated on or before it."""
    r = db.q1("SELECT MAX(fy_end) d FROM fiscal_closes WHERE status='closed'")
    return r["d"] if r else None


def check_open(d: date | str) -> None:
    iso = d if isinstance(d, str) else d.isoformat()
    lock = locked_until()
    if lock and iso <= lock:
        raise LedgerError(f"The financial year is closed up to {lock}; use a date after it")


def create_journal(d: date, description: str, reference: str | None, lines: list[dict], user: str,
                   source: str = "manual", reverses_id: int | None = None) -> int:
    description = description.strip()
    if not description:
        raise LedgerError("A description is required")
    check_open(d)
    clean = _clean_lines(lines)
    with db.tx() as c:
        nxt = c.execute("SELECT COALESCE(MAX(number),0)+1 FROM journals").fetchone()[0]
        cur = c.execute("INSERT INTO journals(number,date,description,reference,source,reverses_id,status,created_by,created_at) "
                        "VALUES (?,?,?,?,?,?,'draft',?,?)",
                        (nxt, d.isoformat(), description, (reference or "").strip() or None, source, reverses_id, user, db.now()))
        jid = cur.lastrowid
        _insert_lines(c, jid, clean)
        db.log(user, "journal", jid, "create", new={"number": nxt, "date": d.isoformat(), "lines": clean}, c=c)
    return jid


DOCUMENT_SOURCES = ("sales_invoice", "sales_credit", "purchase_invoice", "purchase_credit", "receipt", "payment",
                    "receipt_void", "payment_void", "closing", "depreciation", "asset_disposal")


def insert_posted_journal(c, d: date, description: str, reference: str | None, clean: list[dict], source: str,
                          prepared_by: str, posted_by: str) -> int:
    """Write a journal generated from a posted document, inside the caller's transaction. `clean` comes from
    _clean_lines. The document's preparer is the entry's creator and the approver its poster (never the same user)."""
    if prepared_by == posted_by:
        raise LedgerError(SOD_MESSAGE)
    if source != "closing":          # the closing entry itself is dated the last day of the year it closes
        check_open(d)
    nxt = c.execute("SELECT COALESCE(MAX(number),0)+1 FROM journals").fetchone()[0]
    ts = db.now()
    cur = c.execute("INSERT INTO journals(number,date,description,reference,source,status,created_by,created_at,posted_by,posted_at) "
                    "VALUES (?,?,?,?,?,'posted',?,?,?,?)",
                    (nxt, d.isoformat(), description[:300], reference, source, prepared_by, ts, posted_by, ts))
    jid = cur.lastrowid
    _insert_lines(c, jid, clean)
    db.log(posted_by, "journal", jid, "create", note=f"generated from {source}, prepared by {prepared_by}",
           new={"number": nxt, "date": d.isoformat(), "lines": clean}, c=c)
    db.log(posted_by, "journal", jid, "post", field="status", old="draft", new="posted", c=c)
    return jid


def preparers(jid: int) -> list[str]:
    """Users who created the entry or changed its draft. None of them may post it (maker-checker)."""
    j = db.q1("SELECT created_by FROM journals WHERE id=?", (jid,))
    if not j:
        return []
    rows = db.q("SELECT DISTINCT user FROM audit_log WHERE entity='journal' AND entity_id=? AND action='update_draft'", (jid,))
    return sorted({j["created_by"], *(r["user"] for r in rows)})


def get_journal(jid: int) -> dict | None:
    j = db.q1("SELECT * FROM journals WHERE id=?", (jid,))
    if not j:
        return None
    j["lines"] = db.q("SELECT l.*, a.name AS account_name, a.name_ar AS account_name_ar FROM journal_lines l "
                      "LEFT JOIN accounts a ON a.code=l.account_code WHERE l.journal_id=? ORDER BY l.line_no", (jid,))
    j["total_debit"] = r2(sum(x["debit"] for x in j["lines"]))
    j["total_credit"] = r2(sum(x["credit"] for x in j["lines"]))
    j["attachments"] = db.q("SELECT id,original_name,size,mime,sha256,uploaded_by,uploaded_at FROM attachments "
                            "WHERE journal_id=? ORDER BY id", (jid,))
    j["preparers"] = preparers(jid)
    rev = db.q1("SELECT id,number,status FROM journals WHERE reverses_id=?", (jid,))
    j["reversed_by"] = rev
    j["reverses"] = db.q1("SELECT id,number FROM journals WHERE id=?", (j["reverses_id"],)) if j["reverses_id"] else None
    j["document"] = (db.q1("SELECT 'invoice' AS kind, id, doc_type AS type, number FROM invoices WHERE journal_id=?", (jid,))
                     or db.q1("SELECT 'payment' AS kind, id, kind AS type, number, (void_journal_id=?) AS is_void FROM payments "
                            "WHERE journal_id=? OR void_journal_id=?", (jid, jid, jid)))
    if not j["document"] and j["source"] == "asset_disposal":
        j["document"] = db.q1("SELECT 'asset' AS kind, id, code AS number FROM fixed_assets WHERE disposal_journal_id=?", (jid,))
    j["generated"] = j["source"] in DOCUMENT_SOURCES       # generated entries are never reversed by hand
    return j


def list_journals(status: str | None = None) -> list[dict]:
    where, args = "", ()
    if status in ("draft", "posted"):
        where, args = "WHERE j.status=?", (status,)
    return db.q("SELECT j.id,j.number,j.date,j.description,j.reference,j.status,j.source,j.created_by,j.posted_by, "
                "(SELECT COALESCE(SUM(debit),0) FROM journal_lines WHERE journal_id=j.id) AS total "
                f"FROM journals j {where} ORDER BY j.date DESC, j.number DESC", args)


def update_draft(jid: int, d: date, description: str, reference: str | None, lines: list[dict], user: str) -> None:
    j = db.q1("SELECT * FROM journals WHERE id=?", (jid,))
    if j["status"] != "draft":
        raise LedgerError("A posted entry cannot be changed")
    if not description.strip():
        raise LedgerError("A description is required")
    check_open(d)
    clean = _clean_lines(lines)
    old = get_journal(jid)
    with db.tx() as c:
        c.execute("UPDATE journals SET date=?, description=?, reference=? WHERE id=?",
                  (d.isoformat(), description.strip(), (reference or "").strip() or None, jid))
        c.execute("DELETE FROM journal_lines WHERE journal_id=?", (jid,))
        _insert_lines(c, jid, clean)
        db.log(user, "journal", jid, "update_draft",
               old={"date": old["date"], "lines": [{k: x[k] for k in ("account_code", "debit", "credit")} for x in old["lines"]]},
               new={"date": d.isoformat(), "lines": clean}, c=c)


def post_journal(jid: int, user: str) -> None:
    j = get_journal(jid)
    if j["status"] != "draft":
        raise LedgerError("Entry is already posted")
    if user in j["preparers"]:
        raise LedgerError(SOD_MESSAGE)
    _clean_lines([dict(x) for x in j["lines"]])   # re-check balance and accounts at posting time
    with db.tx() as c:
        check_open(j["date"])                       # inside the lock: a year cannot be closed between the check and the post
        c.execute("UPDATE journals SET status='posted', posted_by=?, posted_at=? WHERE id=? AND status='draft'",
                  (user, db.now(), jid))
        db.log(user, "journal", jid, "post", field="status", old="draft", new="posted", c=c)


def reverse_journal(jid: int, d: date, user: str) -> int:
    """Create a draft that swaps the debits and credits of a posted entry. The original never changes."""
    j = get_journal(jid)
    if j["source"] in DOCUMENT_SOURCES:
        raise LedgerError("This entry was generated by a document; correct it from the document (for example with a credit note)")
    if j["status"] != "posted":
        raise LedgerError("Only a posted entry can be reversed; change the draft instead")
    if j["reversed_by"]:
        raise LedgerError(f"Entry {j['number']} already has a reversing entry ({j['reversed_by']['number']})")
    if d.isoformat() < j["date"]:
        raise LedgerError("The reversal date cannot be before the original entry's date")
    check_open(d)
    lines = [{"account_code": x["account_code"], "description": x["description"], "debit": x["credit"], "credit": x["debit"]}
             for x in j["lines"]]
    return create_journal(d, f"عكس القيد {j['number']} / Reversal of entry {j['number']}: {j['description']}"[:300], j["reference"], lines, user,
                          source="reversal", reverses_id=jid)


def set_explanation(jid: int, text: str, user: str) -> None:
    j = db.q1("SELECT * FROM journals WHERE id=?", (jid,))
    text = text.strip()
    with db.tx() as c:
        c.execute("UPDATE journals SET explanation=?, explanation_by=?, explanation_at=? WHERE id=?",
                  (text or None, user, db.now(), jid))
        db.log(user, "journal", jid, "explanation", field="explanation", old=j["explanation"], new=text or None, c=c)


# ------------------------------------------------------------------------------------------ reports
def _check_range(start: date, end: date) -> tuple[str, str]:
    if start > end:
        raise LedgerError("The start date is after the end date")
    return start.isoformat(), end.isoformat()


def _posted_rows(until: str):
    return db.q("SELECT j.id, j.number, j.date, j.source, j.description AS jdesc, l.line_no, l.account_code, l.description, l.debit, l.credit "
                "FROM journal_lines l JOIN journals j ON j.id=l.journal_id WHERE j.status='posted' AND j.date<=? "
                "ORDER BY j.date, j.number, l.line_no", (until,))


def _acct_row(a: dict, **kw) -> dict:
    return {"code": a["code"], "name": a["name"], "name_ar": a["name_ar"], "type": a["type"], **kw}


def trial_balance(start: date, end: date, before_closing: bool = False) -> dict:
    """Opening balance (before start), period movement and closing balance for every account with activity.
    before_closing leaves out year-end closing entries dated in the period (the pre-closing trial balance)."""
    s, e = _check_range(start, end)
    acc = {a["code"]: a for a in accounts()}
    agg: dict[str, dict] = defaultdict(lambda: {"open": 0.0, "debit": 0.0, "credit": 0.0})
    for r in _posted_rows(e):
        if before_closing and r["source"] == "closing" and r["date"] >= s:
            continue
        x = agg[r["account_code"]]
        if r["date"] < s:
            x["open"] += r["debit"] - r["credit"]
        else:
            x["debit"] += r["debit"]
            x["credit"] += r["credit"]
    rows = []
    tot = defaultdict(float)
    for code in sorted(agg):
        x = agg[code]
        close = x["open"] + x["debit"] - x["credit"]
        row = _acct_row(acc[code], opening_debit=r2(max(x["open"], 0)), opening_credit=r2(max(-x["open"], 0)),
                        debit=r2(x["debit"]), credit=r2(x["credit"]),
                        closing_debit=r2(max(close, 0)), closing_credit=r2(max(-close, 0)))
        if any(abs(row[k]) >= TOL for k in ("opening_debit", "opening_credit", "debit", "credit", "closing_debit", "closing_credit")):
            rows.append(row)
            for k in ("opening_debit", "opening_credit", "debit", "credit", "closing_debit", "closing_credit"):
                tot[k] += row[k]
    totals = {k: r2(tot[k]) for k in ("opening_debit", "opening_credit", "debit", "credit", "closing_debit", "closing_credit")}
    return {"from": s, "to": e, "rows": rows, "totals": totals, "before_closing": before_closing,
            "balanced": abs(totals["closing_debit"] - totals["closing_credit"]) < TOL and abs(totals["debit"] - totals["credit"]) < TOL}


def account_statement(code: str, start: date, end: date) -> dict:
    """Ledger card for one account: opening balance, each posted line in the period and the running balance (debit +)."""
    s, e = _check_range(start, end)
    a = account(code)
    if not a:
        raise LedgerError(f"Account '{code}' is not in the chart of accounts")
    rows = db.q("SELECT j.id AS journal_id, j.number, j.date, j.description AS jdesc, l.description, l.debit, l.credit "
                "FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
                "WHERE j.status='posted' AND l.account_code=? AND j.date<=? ORDER BY j.date, j.number, l.line_no", (code, e))
    opening = sum(r["debit"] - r["credit"] for r in rows if r["date"] < s)
    bal, out, td, tc = opening, [], 0.0, 0.0
    for r in rows:
        if r["date"] < s:
            continue
        bal += r["debit"] - r["credit"]
        td += r["debit"]
        tc += r["credit"]
        out.append({"journal_id": r["journal_id"], "number": r["number"], "date": r["date"],
                    "description": r["description"] or r["jdesc"], "debit": r2(r["debit"]), "credit": r2(r["credit"]),
                    "balance": r2(bal)})
    return {"from": s, "to": e, "account": a, "normal": "debit" if a["type"] in DEBIT_NORMAL else "credit",
            "opening": r2(opening), "lines": out, "total_debit": r2(td), "total_credit": r2(tc), "closing": r2(bal)}


def income_statement(start: date, end: date) -> dict:
    s, e = _check_range(start, end)
    acc = {a["code"]: a for a in accounts()}
    amt: dict[str, float] = defaultdict(float)
    for r in _posted_rows(e):
        a = acc[r["account_code"]]
        if r["source"] == "closing":       # closing entries move profit to equity; they are not income or expense
            continue
        if r["date"] >= s and a["type"] in ("revenue", "expense"):
            amt[a["code"]] += (r["credit"] - r["debit"]) if a["type"] == "revenue" else (r["debit"] - r["credit"])

    def section(pred):
        rows = [_acct_row(acc[c], amount=r2(v)) for c, v in sorted(amt.items()) if pred(acc[c]) and abs(v) >= TOL]
        return rows, r2(sum(x["amount"] for x in rows))
    revenue, total_rev = section(lambda a: a["type"] == "revenue")
    cos, total_cos = section(lambda a: a["type"] == "expense" and a["subtype"] == "cost_of_sales")
    opex, total_opex = section(lambda a: a["type"] == "expense" and a["subtype"] != "cost_of_sales")
    gross = r2(total_rev - total_cos)
    net = r2(gross - total_opex)
    return {"from": s, "to": e, "revenue": revenue, "total_revenue": total_rev, "cost_of_sales": cos, "total_cost_of_sales": total_cos,
            "gross_profit": gross, "expenses": opex, "total_expenses": total_opex, "net_profit": net,
            "net_margin": None if abs(total_rev) < TOL else round(net / total_rev, 4)}


def balance_sheet(as_of: date, fy_start: date | None) -> dict:
    """Balances at as_of. Profit is split into the current financial year (from fy_start) and earlier unclosed profit.
    A closing entry dated in the current year is left out, so that year's profit shows on its own line, not in equity."""
    e = as_of.isoformat()
    fys = fy_start.isoformat() if fy_start and fy_start <= as_of else None
    acc = {a["code"]: a for a in accounts()}
    bal: dict[str, float] = defaultdict(float)
    profit_current = profit_prior = 0.0
    for r in _posted_rows(e):
        a = acc[r["account_code"]]
        dr = r["debit"] - r["credit"]
        if fys and r["source"] == "closing" and r["date"] >= fys:
            continue
        if a["type"] in ("revenue", "expense"):
            if fys and r["date"] >= fys:
                profit_current -= dr
            else:
                profit_prior -= dr
        else:
            bal[a["code"]] += dr

    def section(type_, sign):
        rows = [_acct_row(acc[c], amount=r2(sign * v)) for c, v in sorted(bal.items()) if acc[c]["type"] == type_ and abs(v) >= TOL]
        return rows, r2(sum(x["amount"] for x in rows))
    assets, ta = section("asset", 1)
    liabilities, tl = section("liability", -1)
    equity, te = section("equity", -1)
    te_all = r2(te + profit_current + profit_prior)
    return {"as_of": e, "fy_start": fys, "assets": assets, "total_assets": ta, "liabilities": liabilities, "total_liabilities": tl,
            "equity": equity, "profit_current_year": r2(profit_current), "profit_prior_unclosed": r2(profit_prior),
            "total_equity": te_all, "total_liabilities_equity": r2(tl + te_all), "balanced": abs(ta - (tl + te_all)) < TOL}


def vat_summary(start: date, end: date) -> dict:
    """VAT as booked in the ledger for the period: output VAT (credits less debits on vat_output accounts) less input VAT.
    This is a ledger reconciliation figure, not the ZATCA return (which also needs taxable amounts per box)."""
    s, e = _check_range(start, end)
    acc = {a["code"]: a for a in accounts()}
    out_v = in_v = 0.0
    by: dict[str, float] = defaultdict(float)
    for r in _posted_rows(e):
        a = acc[r["account_code"]]
        if r["date"] < s or a["subtype"] not in ("vat_output", "vat_input"):
            continue
        if a["subtype"] == "vat_output":
            out_v += r["credit"] - r["debit"]
            by[a["code"]] += r["credit"] - r["debit"]
        else:
            in_v += r["debit"] - r["credit"]
            by[a["code"]] += r["debit"] - r["credit"]
    return {"from": s, "to": e, "output_vat": r2(out_v), "input_vat": r2(in_v), "net_vat": r2(out_v - in_v),
            "accounts": [_acct_row(acc[c], subtype=acc[c]["subtype"], amount=r2(v)) for c, v in sorted(by.items())],
            "has_vat_accounts": any(a["subtype"] in ("vat_output", "vat_input") for a in acc.values())}


def dashboard(start: date, end: date) -> dict:
    """Figures from posted entries only. Period figures use start..end; balances are cumulative up to end."""
    s, e = _check_range(start, end)
    acc = {a["code"]: a for a in accounts()}
    revenue = expenses = 0.0
    by_expense: dict[str, float] = defaultdict(float)
    monthly: dict[str, dict] = defaultdict(lambda: {"revenue": 0.0, "expenses": 0.0})
    bal: dict[str, float] = defaultdict(float)
    period_ids = set()
    for r in _posted_rows(e):
        a = acc[r["account_code"]]
        dr = r["debit"] - r["credit"]
        if a["subtype"]:
            bal[a["subtype"]] += dr
        if r["date"] < s or r["source"] == "closing":
            continue
        period_ids.add(r["id"])
        m = r["date"][:7]
        if a["type"] == "revenue":
            revenue -= dr
            monthly[m]["revenue"] -= dr
        elif a["type"] == "expense":
            expenses += dr
            by_expense[a["code"]] += dr
            monthly[m]["expenses"] += dr
    net = revenue - expenses
    return {
        "from": s, "to": e, "basis": "posted entries only",
        "revenue": r2(revenue), "expenses": r2(expenses), "net_profit": r2(net),
        "margin": None if abs(revenue) < TOL else round(net / revenue, 4),
        "posted_entries": len(period_ids),
        "cash": r2(bal["cash"]), "receivables": r2(bal["receivable"]), "payables": r2(-bal["payable"]),
        "vat_payable": r2(-bal["vat_output"] - bal["vat_input"]),
        "expenses_by_account": sorted(({"code": c, "name": acc[c]["name"], "name_ar": acc[c]["name_ar"], "amount": r2(v)}
                                       for c, v in by_expense.items() if abs(v) >= TOL), key=lambda x: -x["amount"]),
        "monthly": [{"month": m, "revenue": r2(v["revenue"]), "expenses": r2(v["expenses"])} for m, v in sorted(monthly.items())],
        "drafts": db.q1("SELECT COUNT(*) n FROM journals WHERE status='draft'")["n"],
    }
