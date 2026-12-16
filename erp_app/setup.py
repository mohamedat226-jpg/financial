"""Programme setup: the checklist that takes a new company from an empty database to books ready for daily work,
and the opening balances.

Opening balances follow the usual clearing-account method:
- Customers' and suppliers' balances are entered as opening invoices (one per open invoice, with its own date and due
  date) whose line goes to the opening balance clearing account (subtype 'opening', standard 3900) with no VAT. Aging,
  allocations and statements then work for them like for any invoice.
- Every other balance-sheet account goes into one opening journal entry (source 'opening'), dated the day before the first
  financial year. The server adds the balancing line to the clearing account. The entry is a draft until another user
  posts it (maker-checker), and is corrected like any entry: by changing the draft or reversing it once posted.
- When everything has been entered and posted, the clearing account must be zero: that proves the opening trial balance
  (all accounts, customers and suppliers included) balances. A difference means a balance is missing or wrong.
A company that starts with no earlier books marks "no opening balances" instead.
"""
from __future__ import annotations

from datetime import date, timedelta

from . import db, fixed_assets, ledger, security
from .ledger import TOL, LedgerError, r2

CONTROL_SUBTYPES = ("cash", "receivable", "payable", "vat_input", "vat_output", "opening")
NOT_IN_OPENING_ENTRY = ("receivable", "payable", "opening")      # entered through opening invoices / the balancing line


def clearing_account() -> str | None:
    a = db.q1("SELECT code FROM accounts WHERE subtype='opening' ORDER BY code LIMIT 1")
    return a["code"] if a else None


def opening_journal() -> dict | None:
    """The live opening entry: the latest one with source 'opening' that has not been reversed."""
    return db.q1("SELECT j.* FROM journals j WHERE j.source='opening' AND NOT EXISTS "
                 "(SELECT 1 FROM journals r WHERE r.reverses_id=j.id AND r.status='posted') ORDER BY j.id DESC LIMIT 1")


def _balance(code: str, posted_only: bool = True) -> float:
    return r2(db.q1("SELECT COALESCE(SUM(l.debit-l.credit),0) b FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
                    "WHERE l.account_code=?" + (" AND j.status='posted'" if posted_only else ""), (code,))["b"])


def default_opening_date() -> str | None:
    co = db.q1("SELECT fy_start FROM company WHERE id=1")
    first = db.q1("SELECT MIN(fy_start) d FROM fiscal_closes WHERE status='closed'")
    start = (first and first["d"]) or (co and co["fy_start"])
    return (date.fromisoformat(start) - timedelta(days=1)).isoformat() if start else None


def status() -> dict:
    co = db.q1("SELECT * FROM company WHERE id=1")
    accts = ledger.accounts()
    subs = {a["subtype"] for a in accts if a["subtype"]}
    users = db.q("SELECT username, role FROM users WHERE active=1")
    editors = [u for u in users if security.ROLE_RANK[u["role"]] >= security.ROLE_RANK["accountant"]]
    posters = [u for u in users if security.ROLE_RANK[u["role"]] >= security.ROLE_RANK["financial_manager"]]
    clr = clearing_account()
    oj = opening_journal()
    opening_invoices = db.q("SELECT i.status, COUNT(DISTINCT i.id) n FROM invoices i JOIN invoice_lines l ON l.invoice_id=i.id "
                            "JOIN accounts a ON a.code=l.account_code WHERE a.subtype='opening' GROUP BY i.status")
    oi = {r["status"]: r["n"] for r in opening_invoices}
    clr_bal = _balance(clr) if clr else 0.0
    none = bool(co and co["opening_none"])
    reg = fixed_assets.register(date.today()) if db.q1("SELECT 1 FROM fixed_assets") else None
    steps = [
        {"code": "company", "required": True, "link": "#/settings",
         "done": bool(co and co["name"] and co["name_ar"] and co["fy_start"] and co["fy_end"])},
        {"code": "chart", "required": True, "link": "#/accounts",
         "done": bool(accts) and all(s in subs for s in CONTROL_SUBTYPES),
         "missing": [s for s in CONTROL_SUBTYPES if s not in subs]},
        {"code": "users", "required": True, "link": "#/users",
         "done": len(editors) >= 2 and bool(posters),
         "editors": len(editors), "posters": len(posters)},
        {"code": "opening", "required": True, "link": "#/setup/opening",
         "done": none or bool(oj and oj["status"] == "posted" and not oi.get("draft") and abs(clr_bal) < TOL),
         "none": none, "journal": {"id": oj["id"], "number": oj["number"], "status": oj["status"], "date": oj["date"]} if oj else None,
         "opening_invoices_posted": oi.get("posted", 0), "opening_invoices_draft": oi.get("draft", 0),
         "clearing_account": clr, "clearing_balance": clr_bal},
        {"code": "assets", "required": False, "link": "#/assets",
         "done": bool(reg and reg["reconciled"]), "registered": len(reg["assets"]) if reg else 0},
    ]
    return {"steps": steps, "complete": all(s["done"] for s in steps if s["required"]),
            "opening_date": (oj or {}).get("date") or default_opening_date()}


def opening_accounts() -> list[dict]:
    """Balance-sheet accounts that take an opening balance in the opening entry."""
    return [a for a in ledger.accounts() if a["type"] in ("asset", "liability", "equity") and a["subtype"] not in NOT_IN_OPENING_ENTRY]


def _opening_lines(lines: list[dict]) -> list[dict]:
    clr = clearing_account()
    if not clr:
        raise LedgerError("The chart has no opening balance clearing account (subtype 'opening'). Load the standard chart to add 3900")
    allowed = {a["code"] for a in opening_accounts()}
    out, seen = [], set()
    for ln in lines:
        code = str(ln.get("account_code") or "").strip()
        dr, cr = r2(float(ln.get("debit") or 0)), r2(float(ln.get("credit") or 0))
        if not dr and not cr:
            continue
        if code not in allowed:
            raise LedgerError(f"Account {code} cannot take an opening balance here: only balance-sheet accounts, and customers' "
                              "and suppliers' balances go in as opening invoices")
        if code in seen:
            raise LedgerError(f"Account {code} appears twice")
        seen.add(code)
        out.append({"account_code": code, "description": "رصيد افتتاحي / Opening balance", "debit": dr, "credit": cr})
    if not out:
        raise LedgerError("Enter at least one opening balance")
    diff = r2(sum(x["debit"] - x["credit"] for x in out))
    if abs(diff) >= TOL:
        out.append({"account_code": clr, "description": "موازنة الأرصدة الافتتاحية / Opening balance clearing",
                    "debit": -diff if diff < 0 else 0, "credit": diff if diff > 0 else 0})
    return out


def create_opening(d: date, lines: list[dict], user: str) -> int:
    co = db.q1("SELECT * FROM company WHERE id=1")
    if co["opening_none"]:
        raise LedgerError("The company is marked as having no opening balances")
    if opening_journal():
        raise LedgerError("An opening entry already exists; change its draft, or reverse it before entering a new one")
    if co["fy_start"] and d.isoformat() >= co["fy_start"] and not db.q1("SELECT 1 FROM fiscal_closes WHERE status='closed'"):
        raise LedgerError("Date the opening entry before the first day of the financial year")
    return ledger.create_journal(d, "الأرصدة الافتتاحية / Opening balances", "OPENING", _opening_lines(lines), user, source="opening")


def update_opening(jid: int, d: date, lines: list[dict], user: str) -> None:
    j = db.q1("SELECT * FROM journals WHERE id=? AND source='opening'", (jid,))
    if not j or j["status"] != "draft":
        raise LedgerError("Only a draft opening entry can be changed")
    ledger.update_draft(jid, d, j["description"], j["reference"], _opening_lines(lines), user)


def mark_no_opening(value: bool, user: str) -> None:
    if value and opening_journal():
        raise LedgerError("An opening entry exists; reverse it first")
    with db.tx() as c:
        c.execute("UPDATE company SET opening_none=?, opening_none_by=?, opening_none_at=? WHERE id=1",
                  (1 if value else 0, user, db.now()))
        db.log(user, "company", 1, "update", field="opening_none", new=value, c=c)
