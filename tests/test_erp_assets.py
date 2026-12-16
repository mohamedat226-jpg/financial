"""Masar ERP fixed assets: register, straight-line depreciation runs, disposal, maker-checker, the register's reconciliation
with the ledger, and the year-end closing checks. Runs on its own empty database; every figure is worked out by hand.

Convention: whole months; the month the asset becomes available for use is charged in full, and a later month once it ends.
  VEH-01 vehicle    cost 120,000, from 2025-01-01, 60 months, no residual -> 2,000 a month
  EQ-01  equipment  cost  36,000, from 2025-04-10, 36 months, no residual -> 1,000 a month (April charged in full)
Run to 2025-06-30: VEH 6 months 12,000 + EQ 3 months 3,000 = 15,000.
EQ-01 sold 2025-09-15 for 30,000 + VAT 15 % 4,500: months to 15 Sep = April..August = 5 -> 5,000 due, 3,000 booked,
  catch-up 2,000; carrying amount 36,000 - 5,000 = 31,000; loss 1,000.
Run to 2025-12-31: VEH 12 months 24,000 - 12,000 booked = 12,000 (EQ-01 is gone).
Ledger 1590: Cr 15,000, Dr 3,000, Cr 12,000 = 24,000 credit = VEH-01's accumulated depreciation."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from erp_app import config, fixed_assets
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
    tmp = Path(tempfile.mkdtemp(prefix="erp_fa_"))
    config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH = tmp, tmp / "attachments", tmp / "erp.db"
    admin = _client("admin")
    for u, role in (("acct", "accountant"), ("approver", "financial_manager")):
        assert admin.post("/api/users", json={"username": u, "full_name": u.title(), "password": PW[u], "role": role}).status_code == 200
    assert admin.put("/api/company", json={"name": "Asset Co.", "name_ar": "شركة الأصول", "fy_start": "2025-01-01",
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
    assert erp["approver"].post(f"/api/journals/{j.json()['id']}/post").status_code == 200
    return j.json()["id"]


ASSET = {"asset_account": "1510", "accum_account": "1590", "expense_account": "5410", "residual": 0}


def _lines(erp, jid):
    j = erp["acct"].get(f"/api/journals/{jid}").json()
    return j, sorted((x["account_code"], x["debit"], x["credit"]) for x in j["lines"])


def test_00_month_convention():
    a = {"in_service": "2025-04-10", "life_months": 36, "cost": 36000, "residual": 0}
    assert [fixed_assets.months_to(a, d) for d in ("2025-04-09", "2025-04-10", "2025-05-30", "2025-05-31", "2025-09-15")] == [0, 1, 1, 2, 5]
    assert fixed_assets.life_end(a).isoformat() == "2028-03-31"
    assert fixed_assets.dep_to(a, "2028-03-31") == 36000 and fixed_assets.dep_to(a, "2031-01-01") == 36000
    b = {"in_service": "2025-01-01", "life_months": 7, "cost": 1000, "residual": 0}      # 1,000 / 7 a month
    assert fixed_assets.dep_to(b, "2025-01-31") == 142.86 and fixed_assets.dep_to(b, "2025-07-31") == 1000


def test_01_register_and_validation(erp):
    acct = erp["acct"]
    _post(erp, "2025-01-01", "Capital", [_l("1120", 300000), _l("3110", credit=300000)])
    _post(erp, "2025-01-01", "Vehicle", [_l("1510", 120000), _l("1120", credit=120000)])
    _post(erp, "2025-04-10", "Equipment", [_l("1510", 36000), _l("1120", credit=36000)])
    veh = {**ASSET, "code": "VEH-01", "name": "Delivery van", "name_ar": "سيارة توصيل", "acquired_on": "2025-01-01",
           "in_service": "2025-01-01", "cost": 120000, "life_months": 60}
    bad = [{**veh, "residual": 120000}, {**veh, "in_service": "2024-12-31"}, {**veh, "accum_account": "1510"},
           {**veh, "expense_account": "4110"}, {**veh, "opening_dep": 120000.01}, {**veh, "life_months": 0}, {**veh, "cost": 0}]
    for b in bad:
        assert acct.post("/api/assets", json=b).status_code == 400, b
    r = acct.post("/api/assets", json=veh)
    assert r.status_code == 200, r.text
    ST["veh"] = r.json()["id"]
    assert acct.post("/api/assets", json=veh).status_code == 400                         # code already used
    r = acct.post("/api/assets", json={**ASSET, "code": "EQ-01", "name": "Packing machine", "name_ar": "آلة تغليف",
                                        "acquired_on": "2025-04-10", "in_service": "2025-04-10", "cost": 36000, "life_months": 36})
    ST["eq"] = r.json()["id"]
    assert r.json()["life_end"] == "2028-03-31" and r.json()["editable"]
    reg = acct.get("/api/assets/register?as_of=2025-04-30").json()
    assert reg["total_cost"] == 156000 and reg["reconciled"]
    assert [(x["account_code"], x["kind"], x["register"], x["ledger"]) for x in reg["reconciliation"]] == \
        [("1510", "cost", 156000, 156000), ("1590", "accumulated", 0, 0)]


def test_02_depreciation_run_maker_checker(erp):
    acct, appr = erp["acct"], erp["approver"]
    pv = acct.get("/api/depreciation?run_date=2025-06-30").json()
    assert [(x["code"], x["amount"]) for x in pv["assets"]] == [("EQ-01", 3000), ("VEH-01", 12000)] and pv["total"] == 15000
    assert [(x["account_code"], x["debit"], x["credit"]) for x in pv["lines"]] == [("5410", 15000, 0), ("1590", 0, 15000)]
    assert erp["admin"].get("/api/depreciation?run_date=2099-01-31").json()["blockers"][0]["code"] == "future"
    assert erp["admin"].post("/api/depreciation", json={"run_date": "2099-01-31"}).status_code == 400
    rid = acct.post("/api/depreciation", json={"run_date": "2025-06-30"}).json()["id"]
    assert acct.post("/api/depreciation", json={"run_date": "2025-06-30"}).status_code == 400      # one request at a time
    assert acct.post(f"/api/depreciation/{rid}/approve").status_code == 403                       # accountant cannot post
    assert erp["admin"].delete("/api/depreciation/999").status_code == 400
    r = appr.post(f"/api/depreciation/{rid}/approve")
    assert r.status_code == 200, r.text


def test_03_after_the_run(erp):
    acct = erp["acct"]
    run = [r for r in acct.get("/api/depreciation/runs").json() if r["run_date"] == "2025-06-30"][0]
    assert run["status"] == "posted" and run["total"] == 15000
    j, lines = _lines(erp, run["journal_id"])
    assert lines == [("1590", 0, 15000), ("5410", 15000, 0)] and j["source"] == "depreciation" and j["generated"]
    assert (j["created_by"], j["posted_by"]) == ("acct", run["posted_by"]) and run["posted_by"] != "acct"
    assert acct.post(f"/api/journals/{j['id']}/reverse", json={"date": "2025-07-01"}).status_code == 400
    veh = acct.get(f"/api/assets/{ST['veh']}").json()
    assert (veh["booked"], veh["nbv"], veh["editable"]) == (12000, 108000, False)
    assert acct.put(f"/api/assets/{ST['veh']}", json={**ASSET, "code": "VEH-01", "name": "x", "name_ar": "x", "acquired_on": "2025-01-01",
                                                       "in_service": "2025-01-01", "cost": 1, "life_months": 1}).status_code == 400
    assert acct.delete(f"/api/assets/{ST['veh']}").status_code == 400
    assert acct.post("/api/depreciation", json={"run_date": "2025-06-30"}).status_code == 400      # not after the last run
    reg = acct.get("/api/assets/register?as_of=2025-06-30").json()
    assert reg["reconciled"] and reg["total_booked"] == 15000 and reg["total_nbv"] == 141000


def test_04_disposal(erp):
    acct, appr = erp["acct"], erp["approver"]
    body = {"disposal_date": "2025-09-15", "disposal_proceeds": 30000, "disposal_vat_category": "S", "disposal_account": "1120",
            "gain_account": "4310", "loss_account": "5710", "disposal_reason": "Replaced by a larger machine"}
    p = acct.post(f"/api/assets/{ST['eq']}/disposal/preview", json=body).json()
    assert (p["booked_before"], p["catchup"], p["accumulated"], p["nbv"], p["vat"], p["gain"]) == (3000, 2000, 5000, 31000, 4500, -1000)
    assert acct.post(f"/api/assets/{ST['eq']}/disposal", json={**body, "disposal_reason": " "}).status_code == 400
    assert acct.post(f"/api/assets/{ST['eq']}/disposal", json={**body, "disposal_date": "2025-06-29"}).status_code == 400  # before last run
    assert acct.post(f"/api/assets/{ST['eq']}/disposal", json=body).status_code == 200
    assert acct.post("/api/depreciation", json={"run_date": "2025-12-31"}).status_code == 400       # a disposal is pending
    assert acct.post(f"/api/assets/{ST['eq']}/disposal/approve").status_code == 403
    r = appr.post(f"/api/assets/{ST['eq']}/disposal/approve")
    assert r.status_code == 200, r.text
    eq = r.json()
    assert (eq["status"], eq["disposal_catchup"], eq["disposal_gain"], eq["disposal_vat"]) == ("disposed", 2000, -1000, 4500)
    j, lines = _lines(erp, eq["disposal_journal_id"])
    assert lines == [("1120", 34500, 0), ("1510", 0, 36000), ("1590", 3000, 0), ("2210", 0, 4500), ("5410", 2000, 0), ("5710", 1000, 0)]
    assert j["source"] == "asset_disposal" and j["document"]["kind"] == "asset" and j["date"] == "2025-09-15"
    assert acct.post(f"/api/assets/{ST['eq']}/disposal", json=body).status_code == 400              # already disposed


def test_05_year_end_run_register_and_closing_checks(erp):
    acct, appr = erp["acct"], erp["approver"]
    codes = [b["code"] for b in acct.get("/api/closing").json()["blockers"]]
    assert codes == ["depreciation_due"]
    rid = acct.post("/api/depreciation", json={"run_date": "2025-12-31"}).json()["id"]
    assert "pending_depreciation" in [b["code"] for b in acct.get("/api/closing").json()["blockers"]]
    run = appr.post(f"/api/depreciation/{rid}/approve").json()
    assert run["total"] == 12000
    assert acct.get("/api/closing").json()["blockers"] == []
    reg = acct.get("/api/assets/register?as_of=2025-12-31").json()
    assert [(x["code"], x["cost"], x["booked"], x["nbv"], x["disposed"]) for x in reg["assets"]] == \
        [("EQ-01", 0, 0, 0, True), ("VEH-01", 120000, 24000, 96000, False)]
    assert reg["reconciled"] and [(x["account_code"], x["ledger"]) for x in reg["reconciliation"]] == [("1510", 120000), ("1590", 24000)]
    # income statement 2025: depreciation 15,000 + 2,000 catch-up + 12,000 = 29,000; loss 1,000
    inc = acct.get("/api/reports/income-statement?start=2025-01-01&end=2025-12-31").json()
    flat = {x["code"]: x["amount"] for sec in inc.values() if isinstance(sec, list) for x in sec if isinstance(x, dict) and "code" in x}
    assert flat.get("5410") == 29000 and flat.get("5710") == 1000
