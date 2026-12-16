"""Masar ERP year-end closing: checks before closing, maker-checker, the closing entry, the period lock, and how the
reports treat a closed year. Runs on its own empty database; every figure is worked out by hand in the comments.

The 2025 books (all posted):
  capital 100,000 · sale 20,000 + VAT 3,000 · other income 1,000 · cost of sales 8,000 · rent 5,000 · admin 500
  -> revenue 21,000, expenses 13,500, net profit 7,500; cash 110,500; VAT payable 3,000.
2026: a sale of 10,000 + VAT 1,500 on 1 February."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from erp_app import config
from erp_app.api import app

PW = {"admin": "Admin#12345", "acct": "Account#1234", "approver": "Approver#1234"}
ST = {}


def _client(user):
    c = TestClient(app)
    c.__enter__()
    r = c.post("/api/login", json={"username": user, "password": PW[user]})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
    return c


def _l(code, debit=0, credit=0):
    return {"account_code": code, "debit": debit, "credit": credit}


@pytest.fixture(scope="module")
def erp():
    saved = (config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH)
    tmp = Path(tempfile.mkdtemp(prefix="erp_close_"))
    config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH = tmp, tmp / "attachments", tmp / "erp.db"
    admin = _client("admin")
    for u, role in (("acct", "accountant"), ("approver", "financial_manager")):
        assert admin.post("/api/users", json={"username": u, "full_name": u.title(), "password": PW[u], "role": role}).status_code == 200
    assert admin.put("/api/company", json={"name": "Close Co.", "name_ar": "شركة الإقفال", "fy_start": "2025-01-01",
                                           "fy_end": "2025-12-31"}).status_code == 200
    cs = {"admin": admin, "acct": _client("acct"), "approver": _client("approver")}
    cs["acct"].post("/api/accounts/standard")
    yield cs
    for c in cs.values():
        c.__exit__(None, None, None)
    config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH = saved


def _post(erp, d, desc, lines):
    j = erp["acct"].post("/api/journals", json={"date": d, "description": desc, "lines": lines})
    assert j.status_code == 200, j.text
    r = erp["approver"].post(f"/api/journals/{j.json()['id']}/post")
    assert r.status_code == 200, r.text
    return j.json()["id"]


def test_01_books_and_checks_before_closing(erp):
    acct = erp["acct"]
    _post(erp, "2025-01-01", "Capital", [_l("1120", 100000), _l("3110", credit=100000)])
    _post(erp, "2025-03-10", "Sale", [_l("1120", 23000), _l("4110", credit=20000), _l("2210", credit=3000)])
    _post(erp, "2025-05-20", "Cost of sales", [_l("5110", 8000), _l("1120", credit=8000)])
    _post(erp, "2025-07-01", "Rent", [_l("5310", 5000), _l("1120", credit=5000)])
    _post(erp, "2025-09-15", "Other income", [_l("1120", 1000), _l("4210", credit=1000)])
    ST["sale26"] = _post(erp, "2026-02-01", "Sale 2026", [_l("1120", 11500), _l("4110", credit=10000), _l("2210", credit=1500)])
    # a draft dated in 2025 stops the closing until it is posted
    d = acct.post("/api/journals", json={"date": "2025-11-30", "description": "Stationery", "lines": [_l("5510", 500), _l("1120", credit=500)]}).json()
    pv = acct.get("/api/closing").json()
    assert (pv["fy_start"], pv["fy_end"], pv["equity_account"]) == ("2025-01-01", "2025-12-31", "3210")
    assert [b["code"] for b in pv["blockers"]] == ["draft_entries"]
    body = {"fy_start": "2025-01-01", "fy_end": "2025-12-31", "equity_account": "3210"}
    assert acct.post("/api/closing", json=body).status_code == 400
    erp["approver"].post(f"/api/journals/{d['id']}/post")
    pv = acct.get("/api/closing").json()
    assert pv["blockers"] == [] and (pv["revenue"], pv["expenses"], pv["net_profit"]) == (21000, 13500, 7500)
    # 2026 has not ended, and 2025's profit is not closed yet
    codes = {b["code"] for b in acct.get("/api/closing?fy_start=2026-01-01&fy_end=2026-12-31").json()["blockers"]}
    assert {"not_ended", "prior_open"} <= codes
    assert acct.post("/api/closing", json={**body, "equity_account": "1120"}).status_code == 400     # not an equity account


def test_02_maker_checker(erp):
    acct, approver = erp["acct"], erp["approver"]
    body = {"fy_start": "2025-01-01", "fy_end": "2025-12-31", "equity_account": "3210"}
    cid = approver.post("/api/closing", json=body).json()["id"]
    assert acct.post("/api/closing", json=body).status_code == 400                # one request at a time
    assert approver.post(f"/api/closing/{cid}/approve").status_code == 403         # the requester never approves
    assert acct.post(f"/api/closing/{cid}/approve").status_code == 403             # an accountant cannot post
    assert acct.delete(f"/api/closing/{cid}").json()["status"] == "cancelled"
    ST["cid"] = acct.post("/api/closing", json=body).json()["id"]
    r = approver.post(f"/api/closing/{ST['cid']}/approve")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["status"] == "closed" and f["net_profit"] == 7500 and f["approved_by"] == "approver"
    ST["jid"] = f["journal_id"]
    assert [h["status"] for h in acct.get("/api/closing/history").json()] == ["closed", "cancelled"]


def test_03_closing_entry(erp):
    j = erp["acct"].get(f"/api/journals/{ST['jid']}").json()
    assert (j["date"], j["source"], j["status"], j["created_by"], j["posted_by"]) == ("2025-12-31", "closing", "posted", "acct", "approver")
    assert sorted((x["account_code"], x["debit"], x["credit"]) for x in j["lines"]) == [
        ("3210", 0, 7500), ("4110", 20000, 0), ("4210", 1000, 0), ("5110", 0, 8000), ("5310", 0, 5000), ("5510", 0, 500)]
    assert erp["approver"].post(f"/api/journals/{ST['jid']}/reverse", json={"date": "2026-01-01"}).status_code == 400
    co = erp["acct"].get("/api/company").json()
    assert (co["fy_start"], co["fy_end"]) == ("2026-01-01", "2026-12-31")         # the company moved on to 2026


def test_04_period_is_locked(erp):
    acct, approver = erp["acct"], erp["approver"]
    assert acct.post("/api/journals", json={"date": "2025-12-31", "description": "late", "lines": [_l("5510", 1), _l("1120", credit=1)]}).status_code == 400
    late = acct.post("/api/journals", json={"date": "2026-01-01", "description": "ok", "lines": [_l("5510", 1), _l("1120", credit=1)]}).json()
    assert acct.put(f"/api/journals/{late['id']}", json={"date": "2025-12-30", "description": "back", "lines": [_l("5510", 1), _l("1120", credit=1)]}).status_code == 400
    first = acct.get("/api/journals?status=posted").json()[-1]                      # the 1 January 2025 capital entry
    assert approver.post(f"/api/journals/{first['id']}/reverse", json={"date": "2025-12-31"}).status_code == 400
    cust = acct.post("/api/parties/customer", json={"name": "C", "name_ar": "عميل"}).json()
    inv = {"doc_type": "sales", "party_id": cust["id"], "date": "2025-06-01",
           "lines": [{"description": "x", "quantity": 1, "unit_price": 100, "account_code": "4110"}]}
    assert acct.post("/api/invoices", json=inv).status_code == 400
    assert acct.post("/api/invoices", json={**inv, "date": "2026-03-01"}).status_code == 200
    assert acct.get("/api/closing?fy_start=2025-01-01&fy_end=2025-12-31").json()["blockers"][0]["code"] == "already_closed"
    assert "gap" in {b["code"] for b in acct.get("/api/closing?fy_start=2027-01-01&fy_end=2027-12-31").json()["blockers"]}


def test_05_reports_after_closing(erp):
    acct = erp["acct"]
    inc = acct.get("/api/reports/income-statement?start=2025-01-01&end=2025-12-31").json()
    assert (inc["total_revenue"], inc["net_profit"]) == (21000, 7500)               # the closing entry is not income
    dash = acct.get("/api/reports/dashboard?start=2025-01-01&end=2025-12-31").json()
    assert (dash["revenue"], dash["net_profit"]) == (21000, 7500)
    after = {r["code"]: r for r in acct.get("/api/reports/trial-balance?start=2025-01-01&end=2025-12-31").json()["rows"]}
    assert after["4110"]["closing_credit"] == 0 and after["3210"]["closing_credit"] == 7500
    before = acct.get("/api/reports/trial-balance?start=2025-01-01&end=2025-12-31&before_closing=true").json()
    rows = {r["code"]: r for r in before["rows"]}
    assert rows["4110"]["closing_credit"] == 20000 and "3210" not in rows and before["balanced"]
    # 31 Dec 2025 falls in the closed year: its profit stays on its own line; cash 110,500 = VAT 3,000 + 100,000 + 7,500
    bs = acct.get("/api/reports/balance-sheet?as_of=2025-12-31").json()
    assert (bs["total_assets"], bs["profit_current_year"], bs["profit_prior_unclosed"], bs["balanced"]) == (110500, 7500, 0, True)
    assert [r["code"] for r in bs["equity"]] == ["3110"]
    # in 2026 the 7,500 is in retained earnings; cash 122,000 = VAT 4,500 + 100,000 + 7,500 + 2026 profit 10,000
    bs = acct.get("/api/reports/balance-sheet?as_of=2026-12-31").json()
    eq = {r["code"]: r["amount"] for r in bs["equity"]}
    assert eq == {"3110": 100000, "3210": 7500} and bs["profit_current_year"] == 10000 and bs["profit_prior_unclosed"] == 0
    assert bs["total_assets"] == 122000 and bs["balanced"]
