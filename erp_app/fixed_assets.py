"""Fixed assets: register, straight-line depreciation runs and disposals (property, plant and equipment, IAS 16).

Rules:
- The register does not post the purchase. The cost reaches the ledger through a purchase invoice or a journal entry
  (Dr the asset account). The register report compares the register with the ledger and flags any difference.
- Depreciation is straight-line over the useful life in whole months: depreciation to date D = (cost - residual) x
  months charged / life in months, rounded half-up to 2 dp, and exactly cost - residual once the life has ended. The month
  the asset becomes available for use is charged in full; a later month is charged once it has ended, so the month of a
  disposal is not charged unless the disposal is on its last day. "Opening depreciation" is depreciation already in the ledger when the asset
  was registered (an asset taken over from older books).
- A depreciation run books, for every active asset, the depreciation to the run date not yet booked. One user requests the
  run, a different user with the post permission approves it (maker-checker); approval computes the amounts again inside the
  write lock and writes one posted entry (source 'depreciation'): Dr depreciation expense / Cr accumulated depreciation.
- A disposal is requested by one user and approved by another. Approval writes one posted entry (source 'asset_disposal')
  that books the depreciation still due to the disposal date, removes cost and accumulated depreciation, records the
  proceeds (with output VAT when the sale is standard-rated) and the gain or loss.
- An asset can be changed or deleted only while no depreciation has been booked for it and it has no disposal.
  After that its cost, life and residual value are fixed: changes in estimates are not handled here.
Impairment (IAS 36), revaluation, componentisation and other depreciation methods are not handled here.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from . import db, ledger
from .ledger import TOL, LedgerError, r2

VAT_RATE = {"S": Decimal("0.15"), "Z": Decimal("0"), "E": Decimal("0")}


def money(v) -> float:
    return float(Decimal(repr(float(v))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) + 0.0


def _iso(d: date | str) -> str:
    return d if isinstance(d, str) else d.isoformat()


def _month_index(d: date) -> int:
    return d.year * 12 + d.month - 1


def _is_month_end(d: date) -> bool:
    return (d + timedelta(days=1)).day == 1


def life_end(a: dict) -> date:
    """Last day of the useful life: the end of the last month charged."""
    y, m = divmod(_month_index(date.fromisoformat(a["in_service"])) + int(a["life_months"]), 12)
    return date(y, m + 1, 1) - timedelta(days=1)


def depreciable(a: dict) -> float:
    return r2(a["cost"] - a["residual"])


def months_to(a: dict, d: date | str) -> int:
    """Months charged up to d: the month the asset became available for use counts in full, and any later month counts
    once it has ended (so the month of a disposal on any day but the last is not charged)."""
    d = date.fromisoformat(_iso(d))
    start = date.fromisoformat(a["in_service"])
    if d < start:
        return 0
    n = _month_index(d) - _month_index(start) + (1 if _is_month_end(d) or _month_index(d) == _month_index(start) else 0)
    return max(0, min(int(a["life_months"]), n))


def dep_to(a: dict, d: date | str) -> float:
    """Total straight-line depreciation due up to d: (cost - residual) x months charged / useful life in months."""
    n = months_to(a, d)
    if n >= int(a["life_months"]):
        return depreciable(a)
    v = Decimal(repr(depreciable(a))) * Decimal(n) / Decimal(int(a["life_months"]))
    return float(v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) + 0.0


def _account_ok(code: str, types: tuple[str, ...]) -> dict:
    a = ledger.account(code or "")
    if not a or a["type"] not in types:
        raise LedgerError(f"Account '{code}' is not a {' or '.join(types)} account in the chart")
    return a


# -------------------------------------------------------------------------------------------- register
def booked(aid: int, until: str | None = None, c=None) -> float:
    """Depreciation booked for an asset: opening depreciation, posted runs and the disposal's catch-up (up to `until`)."""
    ex = (c or db.conn()).execute
    a = ex("SELECT opening_dep, disposal_date, disposal_catchup, disposal_journal_id FROM fixed_assets WHERE id=?", (aid,)).fetchone()
    sql = ("SELECT COALESCE(SUM(l.amount),0) FROM depreciation_lines l JOIN depreciation_runs r ON r.id=l.run_id "
           "WHERE l.asset_id=? AND r.status='posted'")
    args: list = [aid]
    if until:
        sql += " AND r.run_date<=?"
        args.append(until)
    total = a["opening_dep"] + ex(sql, args).fetchone()[0]
    if a["disposal_journal_id"] and (not until or a["disposal_date"] <= until):
        total += a["disposal_catchup"] or 0
    return r2(total)


def _row(a: dict, as_of: str | None = None) -> dict:
    a = dict(a)
    a["booked"] = booked(a["id"], as_of)
    a["nbv"] = r2(a["cost"] - a["booked"])
    a["life_end"] = life_end(a).isoformat()
    a["has_depreciation"] = bool(db.q1("SELECT 1 FROM depreciation_lines l JOIN depreciation_runs r ON r.id=l.run_id "
                                       "WHERE l.asset_id=? AND r.status='posted'", (a["id"],)))
    a["disposal_pending"] = bool(a["disposal_requested_by"] and not a["disposal_journal_id"])
    a["editable"] = a["status"] == "active" and not a["has_depreciation"] and not a["disposal_requested_by"]
    return a


def list_assets() -> list[dict]:
    return [_row(a) for a in db.q("SELECT * FROM fixed_assets ORDER BY code")]


def get_asset(aid: int) -> dict | None:
    a = db.q1("SELECT * FROM fixed_assets WHERE id=?", (aid,))
    if not a:
        return None
    a = _row(a)
    a["depreciation"] = db.q("SELECT r.id run_id, r.run_date, l.amount, j.id journal_id, j.number journal_number FROM depreciation_lines l "
                             "JOIN depreciation_runs r ON r.id=l.run_id LEFT JOIN journals j ON j.id=r.journal_id "
                             "WHERE l.asset_id=? AND r.status='posted' ORDER BY r.run_date", (aid,))
    if a["disposal_journal_id"]:
        a["disposal_journal_number"] = db.q1("SELECT number FROM journals WHERE id=?", (a["disposal_journal_id"],))["number"]
    a["history"] = db.q("SELECT ts, user, action, note FROM audit_log WHERE entity='fixed_asset' AND entity_id=? ORDER BY id", (aid,))
    return a


FIELDS = ("code", "name", "name_ar", "asset_account", "accum_account", "expense_account", "acquired_on", "in_service",
          "cost", "residual", "life_months", "opening_dep", "reference", "notes")


def _clean(d: dict, exclude_id: int | None = None) -> dict:
    out = {k: d.get(k) for k in FIELDS}
    for k in ("code", "name", "name_ar", "reference", "notes"):
        out[k] = (str(out[k]).strip() if out[k] is not None else "") or None
    if not out["code"] or not out["name"] or not out["name_ar"]:
        raise LedgerError("Code, English name and Arabic name are required")
    if db.q1("SELECT 1 FROM fixed_assets WHERE code=? AND id<>?", (out["code"], exclude_id or 0)):
        raise LedgerError(f"Asset code '{out['code']}' is already used")
    _account_ok(out["asset_account"], ("asset",))
    _account_ok(out["accum_account"], ("asset",))
    _account_ok(out["expense_account"], ("expense",))
    if out["asset_account"] == out["accum_account"]:
        raise LedgerError("The asset account and the accumulated depreciation account must differ")
    for k in ("acquired_on", "in_service"):
        out[k] = _iso(out[k]) if out[k] else None
    if not out["acquired_on"] or not out["in_service"]:
        raise LedgerError("Acquisition date and available-for-use date are required")
    if out["in_service"] < out["acquired_on"]:
        raise LedgerError("Depreciation cannot start before the asset was acquired")
    out["cost"], out["residual"], out["opening_dep"] = (money(out[k] or 0) for k in ("cost", "residual", "opening_dep"))
    if out["cost"] <= 0:
        raise LedgerError("Cost must be more than zero")
    if out["residual"] < 0 or out["residual"] >= out["cost"]:
        raise LedgerError("Residual value must be zero or more and less than cost")
    try:
        out["life_months"] = int(out["life_months"])
    except (TypeError, ValueError):
        raise LedgerError("Useful life (months) is required") from None
    if not 1 <= out["life_months"] <= 1200:
        raise LedgerError("Useful life must be between 1 and 1200 months")
    if out["opening_dep"] < 0 or out["opening_dep"] > r2(out["cost"] - out["residual"]):
        raise LedgerError("Opening depreciation must be between zero and cost less residual value")
    return out


def create_asset(d: dict, user: str) -> int:
    a = _clean(d)
    with db.tx() as c:
        cols = ",".join(FIELDS)
        cur = c.execute(f"INSERT INTO fixed_assets({cols},status,created_by,created_at) VALUES ({','.join('?' * len(FIELDS))},'active',?,?)",
                        (*[a[k] for k in FIELDS], user, db.now()))
        db.log(user, "fixed_asset", cur.lastrowid, "create", new=a, c=c)
        return cur.lastrowid


def update_asset(aid: int, d: dict, user: str) -> None:
    old = db.q1("SELECT * FROM fixed_assets WHERE id=?", (aid,))
    if not old:
        raise LedgerError("Asset not found")
    if not _row(old)["editable"]:
        raise LedgerError("This asset already has depreciation or a disposal; it can no longer be changed")
    a = _clean(d, aid)
    with db.tx() as c:
        c.execute(f"UPDATE fixed_assets SET {','.join(k + '=?' for k in FIELDS)}, updated_by=?, updated_at=? WHERE id=?",
                  (*[a[k] for k in FIELDS], user, db.now(), aid))
        db.log(user, "fixed_asset", aid, "update", old={k: old[k] for k in FIELDS}, new=a, c=c)


def delete_asset(aid: int, user: str) -> None:
    old = db.q1("SELECT * FROM fixed_assets WHERE id=?", (aid,))
    if not old:
        raise LedgerError("Asset not found")
    if not _row(old)["editable"]:
        raise LedgerError("This asset already has depreciation or a disposal; it cannot be deleted")
    with db.tx() as c:
        c.execute("DELETE FROM fixed_assets WHERE id=?", (aid,))
        db.log(user, "fixed_asset", aid, "delete", old={k: old[k] for k in FIELDS}, c=c)


def register(as_of: date) -> dict:
    """Register at a date, per account, compared with the ledger balances of the asset and accumulated depreciation accounts."""
    e = as_of.isoformat()
    rows, cost_by, accum_by = [], defaultdict(float), defaultdict(float)
    for a in db.q("SELECT * FROM fixed_assets WHERE acquired_on<=? ORDER BY code", (e,)):
        gone = a["disposal_journal_id"] and a["disposal_date"] <= e
        b = 0.0 if gone else booked(a["id"], e)
        row = {"id": a["id"], "code": a["code"], "name": a["name"], "name_ar": a["name_ar"], "asset_account": a["asset_account"],
               "accum_account": a["accum_account"], "cost": 0.0 if gone else a["cost"], "booked": b,
               "nbv": 0.0 if gone else r2(a["cost"] - b), "disposed": bool(gone)}
        rows.append(row)
        cost_by[a["asset_account"]] += row["cost"]
        accum_by[a["accum_account"]] += b

    def ledger_bal(code: str) -> float:
        return r2(db.q1("SELECT COALESCE(SUM(l.debit-l.credit),0) b FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
                        "WHERE j.status='posted' AND j.date<=? AND l.account_code=?", (e, code))["b"])
    acc = {a["code"]: a for a in ledger.accounts()}
    recon = []
    for code, v in sorted(cost_by.items()):
        lb = ledger_bal(code)
        recon.append({"account_code": code, "kind": "cost", "register": r2(v), "ledger": lb, "difference": r2(lb - v)})
    for code, v in sorted(accum_by.items()):
        lb = r2(-ledger_bal(code))
        recon.append({"account_code": code, "kind": "accumulated", "register": r2(v), "ledger": lb, "difference": r2(lb - v)})
    for r in recon:
        a = acc.get(r["account_code"]) or {}
        r["name"], r["name_ar"] = a.get("name"), a.get("name_ar")
    return {"as_of": e, "assets": rows, "total_cost": r2(sum(r["cost"] for r in rows)),
            "total_booked": r2(sum(r["booked"] for r in rows)), "total_nbv": r2(sum(r["nbv"] for r in rows)),
            "reconciliation": recon, "reconciled": all(abs(r["difference"]) < TOL for r in recon)}


# ------------------------------------------------------------------------------------ depreciation runs
def last_run_date() -> str | None:
    r = db.q1("SELECT MAX(run_date) d FROM depreciation_runs WHERE status='posted'")
    return r["d"] if r else None


def _run_amounts(run_date: str, c=None) -> list[dict]:
    """Depreciation due to run_date and not yet booked, per active asset."""
    ex = (c or db.conn()).execute
    out = []
    for a in ex("SELECT * FROM fixed_assets WHERE status='active' AND in_service<=? ORDER BY code", (run_date,)).fetchall():
        a = dict(a)
        amt = r2(dep_to(a, run_date) - booked(a["id"], c=c))
        if amt >= TOL:
            out.append({"asset_id": a["id"], "code": a["code"], "name": a["name"], "name_ar": a["name_ar"], "amount": amt,
                        "expense_account": a["expense_account"], "accum_account": a["accum_account"]})
    return out


def _run_lines(amounts: list[dict], run_date: str) -> list[dict]:
    desc = f"إهلاك حتى {run_date} / Depreciation to {run_date}"
    dr, cr = defaultdict(float), defaultdict(float)
    for x in amounts:
        dr[x["expense_account"]] += x["amount"]
        cr[x["accum_account"]] += x["amount"]
    return ([{"account_code": k, "description": desc, "debit": r2(v), "credit": 0} for k, v in sorted(dr.items())]
            + [{"account_code": k, "description": desc, "debit": 0, "credit": r2(v)} for k, v in sorted(cr.items())])


def run_blockers(run_date: str, today: date | None = None, c=None) -> list[dict]:
    ex = (c or db.conn()).execute
    today = today or date.today()
    out = []
    if run_date > today.isoformat():
        out.append({"code": "future", "date": run_date})
    lock = ledger.locked_until()
    if lock and run_date <= lock:
        out.append({"code": "locked", "date": lock})
    last = ex("SELECT MAX(run_date) FROM depreciation_runs WHERE status='posted'").fetchone()[0]
    if last and run_date <= last:
        out.append({"code": "not_after_last", "date": last})
    n = ex("SELECT COUNT(*) FROM fixed_assets WHERE disposal_requested_by IS NOT NULL AND disposal_journal_id IS NULL").fetchone()[0]
    if n:
        out.append({"code": "pending_disposals", "count": n})
    return out


def run_preview(run_date: date | str) -> dict:
    d = _iso(run_date)
    amounts = _run_amounts(d)
    acc = {a["code"]: a for a in ledger.accounts()}
    lines = _run_lines(amounts, d)
    for ln in lines:
        a = acc.get(ln["account_code"]) or {}
        ln["name"], ln["name_ar"] = a.get("name"), a.get("name_ar")
    return {"run_date": d, "assets": amounts, "lines": lines, "total": r2(sum(x["amount"] for x in amounts)),
            "blockers": run_blockers(d), "last_run": last_run_date(), "locked_until": ledger.locked_until(),
            "pending": db.q1("SELECT * FROM depreciation_runs WHERE status='requested' ORDER BY id DESC LIMIT 1")}


def runs() -> list[dict]:
    return db.q("SELECT r.*, j.number journal_number FROM depreciation_runs r LEFT JOIN journals j ON j.id=r.journal_id ORDER BY r.id DESC")


def request_run(run_date: date, user: str, today: date | None = None) -> int:
    d = run_date.isoformat()
    if db.q1("SELECT 1 FROM depreciation_runs WHERE status='requested'"):
        raise LedgerError("A depreciation run is already waiting for approval")
    b = run_blockers(d, today)
    if b:
        raise LedgerError("The depreciation run cannot be requested: " + ", ".join(x["code"] for x in b))
    if not _run_amounts(d):
        raise LedgerError("There is no depreciation to book up to this date")
    with db.tx() as c:
        cur = c.execute("INSERT INTO depreciation_runs(run_date,status,requested_by,requested_at) VALUES (?,'requested',?,?)",
                        (d, user, db.now()))
        db.log(user, "depreciation_run", cur.lastrowid, "run_request", new={"run_date": d}, c=c)
        return cur.lastrowid


def cancel_run(rid: int, user: str) -> None:
    r = db.q1("SELECT * FROM depreciation_runs WHERE id=?", (rid,))
    if not r or r["status"] != "requested":
        raise LedgerError("There is no open depreciation run request")
    with db.tx() as c:
        c.execute("UPDATE depreciation_runs SET status='cancelled', cancelled_by=?, cancelled_at=? WHERE id=?", (user, db.now(), rid))
        db.log(user, "depreciation_run", rid, "run_cancel", c=c)


def approve_run(rid: int, user: str, today: date | None = None) -> None:
    r = db.q1("SELECT * FROM depreciation_runs WHERE id=?", (rid,))
    if not r or r["status"] != "requested":
        raise LedgerError("There is no open depreciation run request")
    if user == r["requested_by"]:
        raise LedgerError(ledger.SOD_MESSAGE)
    d = r["run_date"]
    with db.tx() as c:            # write lock held: the amounts match the books at this moment
        b = run_blockers(d, today, c)
        if b:
            raise LedgerError("The depreciation run cannot be approved: " + ", ".join(x["code"] for x in b))
        amounts = _run_amounts(d, c)
        if not amounts:
            raise LedgerError("There is no depreciation to book up to this date")
        clean = ledger._clean_lines(_run_lines(amounts, d))
        jid = ledger.insert_posted_journal(c, date.fromisoformat(d), f"إهلاك الأصول الثابتة حتى {d} / Depreciation of fixed assets to {d}",
                                           f"DEP {d}", clean, "depreciation", r["requested_by"], user)
        c.executemany("INSERT INTO depreciation_lines(run_id,asset_id,amount) VALUES (?,?,?)",
                      [(rid, x["asset_id"], x["amount"]) for x in amounts])
        total = r2(sum(x["amount"] for x in amounts))
        c.execute("UPDATE depreciation_runs SET status='posted', total=?, journal_id=?, posted_by=?, posted_at=? WHERE id=?",
                  (total, jid, user, db.now(), rid))
        db.log(user, "depreciation_run", rid, "run_post", note=f"total {total:,.2f}, journal {jid}", c=c)
        for x in amounts:
            db.log(user, "fixed_asset", x["asset_id"], "depreciate", note=f"{x['amount']:,.2f} to {d}", c=c)


# ---------------------------------------------------------------------------------------------- disposals
def _vat_account() -> str:
    a = db.q1("SELECT code FROM accounts WHERE subtype='vat_output' ORDER BY code LIMIT 1")
    if not a:
        raise LedgerError("No account has the 'vat_output' subtype. Load the standard chart or add one first")
    return a["code"]


def _disposal(a: dict, d: str, proceeds: float, vat_category: str, c=None) -> dict:
    """Figures and journal lines of a disposal at date d."""
    b = booked(a["id"], c=c)
    catchup = r2(dep_to(a, d) - b)
    vat = money(Decimal(repr(proceeds)) * VAT_RATE[vat_category]) if proceeds else 0.0
    nbv = r2(a["cost"] - b - catchup)
    gain = r2(proceeds - nbv)
    desc = f"استبعاد أصل {a['code']} / Disposal of asset {a['code']}"
    signed: list[tuple[str, float]] = [
        (a["expense_account"], catchup),            # depreciation still due to the disposal date
        (a["accum_account"], b),                    # accumulated depreciation removed (the catch-up's credit nets out)
        (a["disposal_account"], r2(proceeds + vat)),
        (a["asset_account"], -a["cost"]),
    ]
    if vat:
        signed.append((_vat_account(), -vat))
    if abs(gain) >= TOL:
        signed.append((a["gain_account"], -gain) if gain > 0 else (a["loss_account"], -gain))
    lines = [{"account_code": code, "description": desc, "debit": v if v > 0 else 0, "credit": -v if v < 0 else 0}
             for code, v in signed if abs(v) >= TOL]
    return {"booked_before": b, "catchup": catchup, "accumulated": r2(b + catchup), "nbv": nbv, "proceeds": proceeds,
            "vat": vat, "gain": gain, "lines": lines}


DISPOSAL_FIELDS = ("disposal_date", "disposal_proceeds", "disposal_vat_category", "disposal_account", "gain_account",
                   "loss_account", "disposal_reason")


def _clean_disposal(a: dict, d: dict, today: date | None = None) -> dict:
    today = today or date.today()
    out = {k: d.get(k) for k in DISPOSAL_FIELDS}
    out["disposal_date"] = _iso(out["disposal_date"]) if out["disposal_date"] else None
    dd = out["disposal_date"]
    if not dd:
        raise LedgerError("A disposal date is required")
    if dd < a["acquired_on"]:
        raise LedgerError("The disposal date cannot be before the acquisition date")
    if dd > today.isoformat():
        raise LedgerError("The disposal date cannot be in the future")
    ledger.check_open(dd)
    last = last_run_date()
    if last and dd < last:
        raise LedgerError(f"Depreciation has been booked up to {last}; the disposal date cannot be before it")
    out["disposal_proceeds"] = money(out["disposal_proceeds"] or 0)
    if out["disposal_proceeds"] < 0:
        raise LedgerError("Proceeds cannot be negative")
    if out["disposal_vat_category"] not in VAT_RATE:
        raise LedgerError("VAT category must be S, Z or E")
    if out["disposal_proceeds"]:
        _account_ok(out["disposal_account"], ("asset",))
    else:
        out["disposal_account"] = out["disposal_account"] or None
    _account_ok(out["gain_account"], ("revenue",))
    _account_ok(out["loss_account"], ("expense",))
    out["disposal_reason"] = (out["disposal_reason"] or "").strip() or None
    if not out["disposal_reason"]:
        raise LedgerError("A reason for the disposal is required")
    return out


def disposal_preview(aid: int, d: dict) -> dict:
    a = db.q1("SELECT * FROM fixed_assets WHERE id=?", (aid,))
    if not a:
        raise LedgerError("Asset not found")
    if a["status"] != "active":
        raise LedgerError("This asset has already been disposed of")
    f = _clean_disposal(a, d)
    p = _disposal({**a, **f}, f["disposal_date"], f["disposal_proceeds"], f["disposal_vat_category"])
    acc = {x["code"]: x for x in ledger.accounts()}
    for ln in p["lines"]:
        x = acc.get(ln["account_code"]) or {}
        ln["name"], ln["name_ar"] = x.get("name"), x.get("name_ar")
    return p


def request_disposal(aid: int, d: dict, user: str, today: date | None = None) -> None:
    a = db.q1("SELECT * FROM fixed_assets WHERE id=?", (aid,))
    if not a:
        raise LedgerError("Asset not found")
    if a["status"] != "active":
        raise LedgerError("This asset has already been disposed of")
    if a["disposal_requested_by"]:
        raise LedgerError("A disposal of this asset is already waiting for approval")
    if db.q1("SELECT 1 FROM depreciation_runs WHERE status='requested'"):
        raise LedgerError("A depreciation run is waiting for approval; approve or withdraw it first")
    f = _clean_disposal(a, d, today)
    with db.tx() as c:
        c.execute(f"UPDATE fixed_assets SET {','.join(k + '=?' for k in DISPOSAL_FIELDS)}, disposal_requested_by=?, "
                  "disposal_requested_at=? WHERE id=?", (*[f[k] for k in DISPOSAL_FIELDS], user, db.now(), aid))
        db.log(user, "fixed_asset", aid, "disposal_request", new=f, c=c)


def cancel_disposal(aid: int, user: str) -> None:
    a = db.q1("SELECT * FROM fixed_assets WHERE id=?", (aid,))
    if not a or not a["disposal_requested_by"] or a["disposal_journal_id"]:
        raise LedgerError("There is no open disposal request for this asset")
    with db.tx() as c:
        c.execute(f"UPDATE fixed_assets SET {','.join(k + '=NULL' for k in DISPOSAL_FIELDS)}, disposal_requested_by=NULL, "
                  "disposal_requested_at=NULL WHERE id=?", (aid,))
        db.log(user, "fixed_asset", aid, "disposal_cancel", old={k: a[k] for k in DISPOSAL_FIELDS}, c=c)


def approve_disposal(aid: int, user: str, today: date | None = None) -> None:
    a = db.q1("SELECT * FROM fixed_assets WHERE id=?", (aid,))
    if not a or not a["disposal_requested_by"] or a["disposal_journal_id"]:
        raise LedgerError("There is no open disposal request for this asset")
    if user == a["disposal_requested_by"]:
        raise LedgerError(ledger.SOD_MESSAGE)
    with db.tx() as c:
        f = _clean_disposal(a, a, today)          # checked again: a run or a closing may have happened since the request
        p = _disposal(a, f["disposal_date"], f["disposal_proceeds"], f["disposal_vat_category"], c)
        clean = ledger._clean_lines(p["lines"])
        jid = ledger.insert_posted_journal(c, date.fromisoformat(f["disposal_date"]),
                                           f"استبعاد الأصل {a['code']} / Disposal of asset {a['code']}: {f['disposal_reason']}",
                                           f"FA {a['code']}", clean, "asset_disposal", a["disposal_requested_by"], user)
        c.execute("UPDATE fixed_assets SET status='disposed', disposal_journal_id=?, disposal_catchup=?, disposal_gain=?, "
                  "disposal_vat=?, disposed_by=?, disposed_at=? WHERE id=?",
                  (jid, p["catchup"], p["gain"], p["vat"], user, db.now(), aid))
        db.log(user, "fixed_asset", aid, "dispose", note=f"proceeds {p['proceeds']:,.2f}, gain {p['gain']:,.2f}, journal {jid}", c=c)


def pending_counts(s: str, e: str) -> dict[str, int]:
    """Open requests dated in s..e, for the year-end closing checks."""
    return {
        "pending_depreciation": db.q1("SELECT COUNT(*) n FROM depreciation_runs WHERE status='requested' AND run_date BETWEEN ? AND ?", (s, e))["n"],
        "pending_disposals": db.q1("SELECT COUNT(*) n FROM fixed_assets WHERE disposal_requested_by IS NOT NULL AND disposal_journal_id IS NULL "
                                   "AND disposal_date BETWEEN ? AND ?", (s, e))["n"],
        "depreciation_due": sum(1 for a in db.q("SELECT * FROM fixed_assets WHERE status='active' AND in_service<=?", (e,))
                                if dep_to(a, e) - booked(a["id"], e) >= TOL),
    }
