"""Year-end closing: moves a financial year's revenue and expense balances to an equity account (retained earnings).

Rules:
- One user requests the closing of a year; a different user with the post permission approves it (maker-checker).
- Approval writes one posted journal entry (source 'closing') dated the last day of the year: each revenue and expense
  account is brought to zero and the year's net profit (or loss) goes to the chosen equity account. The figures are
  computed again at approval, inside the write lock, so the entry matches the ledger at that moment.
- A year is closed only when it has ended, nothing dated in it is still a draft (entries, invoices, receipts, payments,
  void requests), earlier years have no unclosed profit, and it follows the last closed year directly.
- After closing, nothing can be dated on or before the year's last day (ledger.check_open). Closing is not reopened here.
- Reports: the income statement and dashboard ignore closing entries, the trial balance can be shown before closing, and the
  balance sheet keeps a closed year's profit on its own line when the report date falls in that year.
- The company's financial year moves on to the next year when the year it shows is closed.
Statutory reserves, zakat and dividends are not booked here: they are separate entries the user decides on.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from . import db, fixed_assets, ledger
from .ledger import TOL, LedgerError, r2


def _iso(d: date | str) -> str:
    return d if isinstance(d, str) else d.isoformat()


def _next_year(start: str, end: str) -> tuple[str, str]:
    """The twelve months after a year: from the day after it ends to the day before the same date a year later."""
    ns = date.fromisoformat(end) + timedelta(days=1)
    try:
        after = ns.replace(year=ns.year + 1)
    except ValueError:            # 29 February
        after = date(ns.year + 1, 3, 1)
    return ns.isoformat(), (after - timedelta(days=1)).isoformat()


def default_equity_account() -> str | None:
    eq = [a for a in ledger.accounts() if a["type"] == "equity"]
    named = [a for a in eq if a["code"] == "3210"]
    return (named or eq or [{"code": None}])[0]["code"]


def _pl_balances(s: str, e: str) -> dict[str, float]:
    """Debit-positive balance of each revenue and expense account from posted entries dated s..e, closing entries excluded."""
    rows = db.q("SELECT l.account_code, SUM(l.debit-l.credit) b FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
                "JOIN accounts a ON a.code=l.account_code WHERE j.status='posted' AND j.source<>'closing' AND j.date BETWEEN ? AND ? "
                "AND a.type IN ('revenue','expense') GROUP BY l.account_code", (s, e))
    return {r["account_code"]: r2(r["b"]) for r in rows if abs(r["b"]) >= TOL}


def blockers(s: str, e: str, today: date | None = None) -> list[dict]:
    """Reasons the year s..e cannot be closed yet: a list of {code, count/date} the UI words in both languages."""
    today = today or date.today()
    out = []
    if s > e:
        out.append({"code": "range"})
        return out
    if e >= today.isoformat():
        out.append({"code": "not_ended", "date": e})
    lock = ledger.locked_until()
    if lock and s <= lock:
        out.append({"code": "already_closed", "date": lock})
    elif lock and s != (date.fromisoformat(lock) + timedelta(days=1)).isoformat():
        out.append({"code": "gap", "date": (date.fromisoformat(lock) + timedelta(days=1)).isoformat()})
    prior = db.q1("SELECT COALESCE(SUM(l.debit-l.credit),0) b, COUNT(*) n FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
                  "JOIN accounts a ON a.code=l.account_code WHERE j.status='posted' AND j.date<? AND a.type IN ('revenue','expense')", (s,))
    if prior["n"] and abs(prior["b"]) >= TOL:
        out.append({"code": "prior_open", "amount": r2(-prior["b"])})
    counts = {
        "draft_entries": db.q1("SELECT COUNT(*) n FROM journals WHERE status='draft' AND date BETWEEN ? AND ?", (s, e))["n"],
        "draft_invoices": db.q1("SELECT COUNT(*) n FROM invoices WHERE status='draft' AND date BETWEEN ? AND ?", (s, e))["n"],
        "draft_payments": db.q1("SELECT COUNT(*) n FROM payments WHERE status='draft' AND date BETWEEN ? AND ?", (s, e))["n"],
        "pending_voids": db.q1("SELECT COUNT(*) n FROM payments WHERE void_requested_by IS NOT NULL AND void_journal_id IS NULL "
                               "AND void_date BETWEEN ? AND ?", (s, e))["n"],
    }
    counts.update(fixed_assets.pending_counts(s, e))
    out += [{"code": k, "count": n} for k, n in counts.items() if n]
    tb = ledger.trial_balance(date.fromisoformat(s), date.fromisoformat(e))
    if not tb["balanced"]:
        out.append({"code": "unbalanced"})
    return out


def _lines(bal: dict[str, float], equity: str) -> tuple[list[dict], float]:
    """Closing lines: each account brought to zero, the difference to equity. Returns (lines, net profit)."""
    desc = "إقفال السنة المالية / Year-end closing"
    lines = [{"account_code": c, "description": desc, "debit": -b if b < 0 else 0, "credit": b if b > 0 else 0}
             for c, b in sorted(bal.items())]
    profit = r2(-sum(bal.values()))           # revenue is credit (negative), expense debit (positive)
    if abs(profit) >= TOL:
        lines.append({"account_code": equity, "description": desc, "debit": -profit if profit < 0 else 0,
                      "credit": profit if profit > 0 else 0})
    return lines, profit


def preview(start: date | str, end: date | str, equity: str | None) -> dict:
    s, e = _iso(start), _iso(end)
    acc = {a["code"]: a for a in ledger.accounts()}
    equity = equity or default_equity_account()
    bal = _pl_balances(s, e) if s <= e else {}
    lines, profit = _lines(bal, equity or "")
    revenue = r2(-sum(b for c, b in bal.items() if acc[c]["type"] == "revenue"))
    expenses = r2(sum(b for c, b in bal.items() if acc[c]["type"] == "expense"))
    for ln in lines:
        a = acc.get(ln["account_code"]) or {}
        ln["name"], ln["name_ar"] = a.get("name"), a.get("name_ar")
    pending = db.q1("SELECT * FROM fiscal_closes WHERE status='requested' ORDER BY id DESC LIMIT 1")
    return {"fy_start": s, "fy_end": e, "equity_account": equity,
            "equity_ok": bool(equity and equity in acc and acc[equity]["type"] == "equity"),
            "revenue": revenue, "expenses": expenses, "net_profit": profit, "lines": lines,
            "blockers": blockers(s, e), "locked_until": ledger.locked_until(), "pending": pending,
            "equity_accounts": [{"code": a["code"], "name": a["name"], "name_ar": a["name_ar"]} for a in acc.values() if a["type"] == "equity"]}


def history() -> list[dict]:
    rows = db.q("SELECT f.*, j.number AS journal_number FROM fiscal_closes f LEFT JOIN journals j ON j.id=f.journal_id ORDER BY f.id DESC")
    return rows


def request(start: date, end: date, equity: str, user: str) -> int:
    s, e = start.isoformat(), end.isoformat()
    a = ledger.account(equity or "")
    if not a or a["type"] != "equity":
        raise LedgerError("Choose an equity account (retained earnings) to receive the year's profit")
    if db.q1("SELECT 1 FROM fiscal_closes WHERE status='requested'"):
        raise LedgerError("A year-end closing is already waiting for approval")
    if blockers(s, e):
        raise LedgerError("The year cannot be closed yet; see the checks on the closing page")
    with db.tx() as c:
        cur = c.execute("INSERT INTO fiscal_closes(fy_start,fy_end,equity_account,status,requested_by,requested_at) VALUES (?,?,?,?,?,?)",
                        (s, e, equity, "requested", user, db.now()))
        db.log(user, "closing", cur.lastrowid, "close_request", new={"fy_start": s, "fy_end": e, "equity_account": equity}, c=c)
        return cur.lastrowid


def cancel(cid: int, user: str) -> None:
    f = db.q1("SELECT * FROM fiscal_closes WHERE id=?", (cid,))
    if not f or f["status"] != "requested":
        raise LedgerError("There is no open closing request")
    with db.tx() as c:
        c.execute("UPDATE fiscal_closes SET status='cancelled', cancelled_by=?, cancelled_at=? WHERE id=? AND status='requested'",
                  (user, db.now(), cid))
        db.log(user, "closing", cid, "close_cancel", c=c)


def approve(cid: int, user: str) -> None:
    f = db.q1("SELECT * FROM fiscal_closes WHERE id=?", (cid,))
    if not f or f["status"] != "requested":
        raise LedgerError("There is no open closing request")
    if user == f["requested_by"]:
        raise LedgerError(ledger.SOD_MESSAGE)
    s, e = f["fy_start"], f["fy_end"]
    with db.tx() as c:      # the write lock is held: nothing can be posted between the checks and the closing entry
        b = blockers(s, e)
        if b:
            raise LedgerError("The year cannot be closed yet: " + ", ".join(x["code"] for x in b))
        lines, profit = _lines(_pl_balances(s, e), f["equity_account"])
        jid = None
        if len(lines) >= 2:
            clean = ledger._clean_lines(lines)
            jid = ledger.insert_posted_journal(c, date.fromisoformat(e), f"إقفال السنة المالية {s} – {e} / Year-end closing {s} – {e}",
                                               f"FY {s[:4]}" if s[:4] == e[:4] else f"FY {s[:4]}/{e[:4]}", clean, "closing",
                                               f["requested_by"], user)
        c.execute("UPDATE fiscal_closes SET status='closed', approved_by=?, approved_at=?, journal_id=?, net_profit=? WHERE id=?",
                  (user, db.now(), jid, profit, cid))
        db.log(user, "closing", cid, "close", note=f"net profit {profit:,.2f}, journal {jid}", c=c)
        co = c.execute("SELECT fy_start, fy_end FROM company WHERE id=1").fetchone()
        if co and co["fy_start"] == s and co["fy_end"] == e:       # move the company to the next financial year
            ns, ne = _next_year(s, e)
            c.execute("UPDATE company SET fy_start=?, fy_end=?, updated_by=?, updated_at=? WHERE id=1", (ns, ne, user, db.now()))
            db.log(user, "company", 1, "update", old={"fy_start": s, "fy_end": e}, new={"fy_start": ns, "fy_end": ne},
                   note="financial year moved on after closing", c=c)


def fy_containing(d: date) -> str | None:
    """Start of the closed financial year that contains d, if any."""
    r = db.q1("SELECT fy_start FROM fiscal_closes WHERE status='closed' AND fy_start<=? AND fy_end>=?", (d.isoformat(), d.isoformat()))
    return r["fy_start"] if r else None
