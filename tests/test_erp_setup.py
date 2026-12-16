"""Masar ERP programme setup: the checklist and the opening balances (clearing-account method). Own empty database.

Opening trial balance at 2025-12-31 (worked by hand):
  Dr  1120 bank 50,000 · 1210 customers 11,500 · 1510 property and equipment 120,000           = 181,500
  Cr  1590 accumulated depreciation 24,000 · 2210 VAT output 3,000 · 2110 suppliers 4,000
      3110 capital 100,000 · 3210 retained earnings 50,500                                     = 181,500
Customers and suppliers go in as opening invoices against 3900 (Cr 11,500 / Dr 4,000 -> 7,500 credit).
The opening entry holds the rest: Dr 170,000, Cr 177,500, so the server adds Dr 3900 7,500. 3900 then nets to zero."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from erp_app import config
from erp_app.api import app

PW = {"admin": "Admin#12345", "acct": "Account#1234", "approver": "Approver#1234"}


def _client(user):
    c = TestClient(app)
    c.__enter__()
    r = c.post("/api/login", json={"username": user, "password": PW[user]})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
    return c


@pytest.fixture(scope="module")
def erp():
    saved = (config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH)
    tmp = Path(tempfile.mkdtemp(prefix="erp_setup_"))
    config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH = tmp, tmp / "attachments", tmp / "erp.db"
    cs = {"admin": _client("admin")}
    yield cs
    for c in cs.values():
        c.__exit__(None, None, None)
    config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH = saved


def _steps(c):
    s = c.get("/api/setup").json()
    return s, {x["code"]: x for x in s["steps"]}


def test_01_checklist_from_an_empty_database(erp):
    admin = erp["admin"]
    s, st = _steps(admin)
    assert not s["complete"] and [k for k, v in st.items() if v["done"]] == []
    assert admin.put("/api/company", json={"name": "Setup Co.", "name_ar": "شركة الإعداد", "fy_start": "2026-01-01",
                                           "fy_end": "2026-12-31"}).status_code == 200
    assert admin.post("/api/accounts/standard").json()["added"] == 23
    for u, role in (("acct", "accountant"), ("approver", "financial_manager")):
        assert admin.post("/api/users", json={"username": u, "full_name": u.title(), "password": PW[u], "role": role}).status_code == 200
    erp["acct"], erp["approver"] = _client("acct"), _client("approver")
    s, st = _steps(admin)
    assert (st["company"]["done"], st["chart"]["done"], st["users"]["done"], st["opening"]["done"]) == (True, True, True, False)
    assert s["opening_date"] == "2025-12-31" and st["opening"]["clearing_account"] == "3900" and not s["complete"]


def _invoice(erp, kind, party, d, due, amount, cat="E", ref=None):
    acct = erp["acct"]
    p = acct.post(f"/api/parties/{'customer' if kind == 'sales' else 'supplier'}", json={"name": party, "name_ar": party}).json()
    body = {"doc_type": kind, "party_id": p["id"], "date": d, "due_date": due, "supplier_ref": ref,
            "lines": [{"description": "رصيد افتتاحي / Opening balance", "quantity": 1, "unit_price": amount, "account_code": "3900", "vat_category": cat}]}
    return acct.post("/api/invoices", json=body)


def test_02_opening_invoices(erp):
    assert _invoice(erp, "sales", "Bad VAT", "2025-11-20", "2025-12-20", 100, cat="S").status_code == 400   # no VAT on openings
    r = _invoice(erp, "sales", "Customer A", "2025-11-20", "2025-12-20", 11500)
    assert r.status_code == 200, r.text
    assert (r.json()["vat"], r.json()["total"]) == (0, 11500)
    assert erp["approver"].post(f"/api/invoices/{r.json()['id']}/post").status_code == 200
    r = _invoice(erp, "purchase", "Supplier B", "2025-12-10", "2026-01-09", 4000, ref="OB-1")
    assert erp["approver"].post(f"/api/invoices/{r.json()['id']}/post").status_code == 200
    _, st = _steps(erp["admin"])
    assert st["opening"]["opening_invoices_posted"] == 2 and st["opening"]["clearing_balance"] == -7500


LINES = [{"account_code": "1120", "debit": 50000}, {"account_code": "1510", "debit": 120000}, {"account_code": "1590", "credit": 24000},
         {"account_code": "2210", "credit": 3000}, {"account_code": "3110", "credit": 100000}, {"account_code": "3210", "credit": 50500}]


def test_03_opening_entry(erp):
    acct, appr = erp["acct"], erp["approver"]
    for bad in ([*LINES, {"account_code": "1210", "debit": 1}], [*LINES, {"account_code": "4110", "credit": 1}],
                [*LINES, {"account_code": "1120", "debit": 1}], [{"account_code": "1120"}]):
        assert acct.post("/api/setup/opening", json={"date": "2025-12-31", "lines": bad}).status_code == 400
    assert acct.post("/api/setup/opening", json={"date": "2026-01-01", "lines": LINES}).status_code == 400   # inside the year
    r = acct.post("/api/setup/opening", json={"date": "2025-12-31", "lines": LINES})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source"] == "opening" and j["status"] == "draft" and (j["total_debit"], j["total_credit"]) == (177500, 177500)
    assert [(x["account_code"], x["debit"], x["credit"]) for x in j["lines"]][-1] == ("3900", 7500, 0)
    assert acct.post("/api/setup/opening", json={"date": "2025-12-31", "lines": LINES}).status_code == 400   # only one
    assert erp["admin"].post("/api/setup/no-opening", json={"none": True}).status_code == 400
    assert acct.post("/api/setup/no-opening", json={"none": True}).status_code == 403
    assert acct.post(f"/api/journals/{j['id']}/post").status_code == 403
    s, st = _steps(acct)
    assert st["opening"]["journal"]["status"] == "draft" and not s["complete"]
    assert appr.post(f"/api/journals/{j['id']}/post").status_code == 200
    s, st = _steps(acct)
    assert st["opening"]["clearing_balance"] == 0 and st["opening"]["done"] and s["complete"]


def test_04_reports_after_opening(erp):
    acct = erp["acct"]
    bs = acct.get("/api/reports/balance-sheet?as_of=2026-01-01").json()
    assert (bs["total_assets"], bs["total_liabilities"], bs["total_equity"], bs["balanced"]) == (157500, 7000, 150500, True)
    assert "3900" not in [x["code"] for x in bs["equity"]]
    ag = acct.get("/api/reports/aging?kind=customer&as_of=2026-01-31").json()
    assert ag["reconciled"] and ag["totals"]["total"] == 11500 and ag["totals"]["d31_60"] == 11500
    ap = acct.get("/api/reports/aging?kind=supplier&as_of=2026-01-31").json()
    assert ap["reconciled"] and ap["totals"]["d1_30"] == 4000
    tb = acct.get("/api/reports/trial-balance?start=2026-01-01&end=2026-12-31").json()
    assert tb["balanced"]


def test_05_new_company_without_opening_balances(erp, tmp_path):
    saved = config.DB_PATH
    config.DB_PATH = tmp_path / "fresh.db"
    from erp_app import db, setup
    db.init()
    try:
        assert not {x["code"]: x for x in setup.status()["steps"]}["opening"]["done"]
        setup.mark_no_opening(True, "admin")
        assert {x["code"]: x for x in setup.status()["steps"]}["opening"]["done"]
    finally:
        config.DB_PATH = saved
