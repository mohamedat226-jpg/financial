"""Masar ERP (standalone accounting app): users and roles, company settings, chart of accounts, maker-checker posting,
reversals and the financial reports. Every expected figure below is worked out by hand from the entries in `books`."""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from erp_app.api import app

PW = {"admin": "Admin#12345", "acct": "Account#1234", "approver": "Approver#1234", "viewer": "Viewer#12345"}


def _line(code, debit=0, credit=0, desc=None):
    return {"account_code": code, "debit": debit, "credit": credit, "description": desc}


def _client(user):
    c = TestClient(app)
    c.__enter__()
    r = c.post("/api/login", json={"username": user, "password": PW[user]})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
    return c


@pytest.fixture(scope="module")
def erp():
    admin = _client("admin")
    for u, role in (("acct", "accountant"), ("approver", "financial_manager"), ("viewer", "viewer")):
        assert admin.post("/api/users", json={"username": u, "full_name": u.title(), "password": PW[u], "role": role}).status_code == 200
    cs = {"admin": admin, **{u: _client(u) for u in ("acct", "approver", "viewer")}}
    yield cs
    for c in cs.values():
        c.__exit__(None, None, None)


def test_01_users_and_roles(erp):
    admin, viewer, acct = erp["admin"], erp["viewer"], erp["acct"]
    me = acct.get("/api/me").json()
    assert me["role"] == "accountant" and me["permissions"]["edit"] and not me["permissions"]["post"]
    assert admin.post("/api/users", json={"username": "acct", "full_name": "x", "password": "Another#123", "role": "viewer"}).status_code == 400
    assert admin.post("/api/users", json={"username": "bad", "full_name": "x", "password": "Another#123", "role": "partner"}).status_code == 400
    assert acct.get("/api/users").status_code == 403
    assert viewer.post("/api/accounts/standard").status_code == 403
    admin_id = admin.get("/api/me").json()["id"]
    assert admin.put(f"/api/users/{admin_id}", json={"active": False}).status_code == 400      # cannot lock yourself out
    tmp = admin.post("/api/users", json={"username": "temp", "full_name": "Temp", "password": "Temp#12345", "role": "viewer"}).json()
    assert admin.put(f"/api/users/{tmp['id']}", json={"active": False}).json()["active"] == 0
    assert TestClient(app).post("/api/login", json={"username": "temp", "password": "Temp#12345"}).status_code == 401


def test_02_company_settings(erp):
    admin, acct = erp["admin"], erp["acct"]
    body = {"name": "Test Trading Co.", "name_ar": "شركة الاختبار التجارية", "vat_number": "300000000000003",
            "cr_number": "1010000000", "city": "Riyadh", "fy_start": "2026-01-01", "fy_end": "2026-12-31"}
    assert acct.put("/api/company", json=body).status_code == 403
    assert admin.put("/api/company", json={**body, "vat_number": "123456789012345"}).status_code == 400
    assert admin.put("/api/company", json={**body, "cr_number": "12"}).status_code == 400
    assert admin.put("/api/company", json={**body, "fy_end": "2025-12-31"}).status_code == 400
    c = admin.put("/api/company", json=body).json()
    assert c["vat_number"] == "300000000000003" and c["fy_end"] == "2026-12-31" and c["updated_by"] == "admin"


def test_03_chart_starts_empty_and_loads_on_request(erp):
    acct = erp["acct"]
    assert acct.get("/api/accounts").json() == []
    assert acct.post("/api/accounts/standard").json()["added"] == 20
    assert acct.post("/api/accounts/standard").json()["added"] == 0
    ok = {"code": "5610", "name": "Bank charges", "name_ar": "عمولات بنكية", "type": "expense"}
    assert acct.post("/api/accounts", json=ok).status_code == 200
    assert acct.post("/api/accounts", json=ok).status_code == 400                       # duplicate
    assert acct.post("/api/accounts", json={**ok, "code": "56A"}).status_code == 400    # digits only
    assert acct.post("/api/accounts", json={**ok, "code": "5620", "subtype": "bank"}).status_code == 400
    codes = {a["code"]: a for a in acct.get("/api/accounts").json()}
    assert codes["5110"]["subtype"] == "cost_of_sales" and len(codes) == 21


@pytest.mark.parametrize("lines, needle", [
    ([_line("1310", 100)], "at least two lines"),
    ([_line("1310", 100), _line("1120", credit=90)], "not balanced"),
    ([_line("1310", 100, 100), _line("1120", credit=0)], "either a debit or a credit"),
    ([_line("1310", -5), _line("1120", credit=-5)], "negative"),
    ([_line("9999", 100), _line("1120", credit=100)], "not in the chart"),
])
def test_04_rejects_invalid_entries(erp, lines, needle):
    r = erp["acct"].post("/api/journals", json={"date": "2026-03-01", "description": "x", "lines": lines})
    assert r.status_code == 400 and needle in r.json()["detail"]


BOOKS = [   # (date, description, lines) – prepared by the accountant, posted by the financial manager
    ("2025-12-31", "Opening capital", [_line("1120", 100000), _line("3110", credit=100000)]),
    ("2025-06-30", "Prior-year sale", [_line("1120", 10000), _line("4110", credit=10000)]),
    ("2026-01-15", "Credit sale", [_line("1210", 11500), _line("4110", credit=10000), _line("2210", credit=1500)]),
    ("2026-02-10", "Inventory purchase", [_line("1310", 8000), _line("1410", 1200), _line("2110", credit=9200)]),
    ("2026-02-20", "Cost of goods sold", [_line("5110", 6000), _line("1310", credit=6000)]),
    ("2026-03-31", "March salaries", [_line("5210", 2000), _line("1120", credit=2000)]),
    ("2026-04-05", "Customer collection", [_line("1120", 11500), _line("1210", credit=11500)]),
]


@pytest.fixture(scope="module")
def books(erp):
    acct, approver = erp["acct"], erp["approver"]
    ids = {}
    for d, desc, lines in BOOKS:
        j = acct.post("/api/journals", json={"date": d, "description": desc, "lines": lines}).json()
        assert j["status"] == "draft" and j["preparers"] == ["acct"]
        p = approver.post(f"/api/journals/{j['id']}/post")
        assert p.status_code == 200 and p.json()["posted_by"] == "approver"
        ids[desc] = j["id"]
    draft = acct.post("/api/journals", json={"date": "2026-03-01", "description": "Rent (draft)",
                                             "lines": [_line("5310", 999), _line("1120", credit=999)]}).json()
    ids["draft"] = draft["id"]
    return ids


def test_05_maker_checker(erp, books):
    acct, approver, admin = erp["acct"], erp["approver"], erp["admin"]
    jid = books["draft"]
    assert acct.post(f"/api/journals/{jid}/post").status_code == 403          # an accountant cannot post at all
    j = admin.post("/api/journals", json={"date": "2026-05-01", "description": "Admin entry",
                                          "lines": [_line("5510", 50), _line("1110", credit=50)]}).json()
    r = admin.post(f"/api/journals/{j['id']}/post")
    assert r.status_code == 403 and "Segregation of duties" in r.json()["detail"]   # no exemption for admin
    body = {"date": "2026-05-01", "description": "Admin entry", "lines": [_line("5510", 60), _line("1110", credit=60)]}
    assert approver.put(f"/api/journals/{j['id']}", json=body).status_code == 200
    assert approver.get(f"/api/journals/{j['id']}").json()["preparers"] == ["admin", "approver"]
    assert approver.post(f"/api/journals/{j['id']}/post").status_code == 403         # editing the draft makes you a preparer
    hist = acct.get(f"/api/journals/{books['Credit sale']}/history").json()
    assert [h["action"] for h in hist] == ["create", "post"] and hist[1]["user"] == "approver"


def test_06_posted_entry_is_locked(erp, books):
    acct = erp["acct"]
    jid = books["Credit sale"]
    body = {"date": "2026-01-15", "description": "changed", "lines": [_line("1210", 1), _line("4110", credit=1)]}
    assert acct.put(f"/api/journals/{jid}", json=body).status_code == 409
    assert erp["approver"].post(f"/api/journals/{jid}/post").status_code == 409
    j = acct.put(f"/api/journals/{jid}/explanation", json={"text": "Invoice INV-1 to a customer on 30 days"}).json()
    assert j["explanation_by"] == "acct" and j["total_debit"] == 11500
    pdf = b"%PDF-1.4\n%test\n"
    assert acct.post(f"/api/journals/{jid}/attachments", files={"file": ("inv.pdf", io.BytesIO(pdf), "application/pdf")}).status_code == 200
    assert acct.post(f"/api/journals/{jid}/attachments", files={"file": ("inv.pdf", io.BytesIO(b"MZ.."), "application/pdf")}).status_code == 400
    assert acct.post(f"/api/journals/{jid}/attachments", files={"file": ("x.exe", io.BytesIO(b"MZ"), "application/octet-stream")}).status_code == 400
    att = acct.get(f"/api/journals/{jid}").json()["attachments"]
    assert len(att) == 1 and acct.get(f"/api/attachments/{att[0]['id']}").content == pdf
    assert acct.get("/api/journals/99999").status_code == 404


def test_07_income_statement(erp, books):
    r = erp["viewer"].get("/api/reports/income-statement").json()     # defaults to the financial year
    assert (r["from"], r["to"]) == ("2026-01-01", "2026-12-31")
    assert (r["total_revenue"], r["total_cost_of_sales"], r["gross_profit"]) == (10000, 6000, 4000)
    assert (r["total_expenses"], r["net_profit"], r["net_margin"]) == (2000, 2000, 0.2)   # the draft rent is excluded
    assert [x["code"] for x in r["expenses"]] == ["5210"]


def test_08_balance_sheet_balances(erp, books):
    b = erp["viewer"].get("/api/reports/balance-sheet", params={"as_of": "2026-12-31"}).json()
    assert {x["code"]: x["amount"] for x in b["assets"]} == {"1120": 119500, "1310": 2000, "1410": 1200}
    assert b["total_assets"] == 122700 and b["total_liabilities"] == 10700
    assert (b["profit_current_year"], b["profit_prior_unclosed"], b["total_equity"]) == (2000, 10000, 112000)
    assert b["total_liabilities_equity"] == 122700 and b["balanced"] is True


def test_09_trial_balance(erp, books):
    t = erp["viewer"].get("/api/reports/trial-balance").json()
    rows = {x["code"]: x for x in t["rows"]}
    assert rows["1120"]["opening_debit"] == 110000 and rows["1120"]["closing_debit"] == 119500
    assert rows["4110"]["opening_credit"] == 10000 and rows["4110"]["closing_credit"] == 20000
    assert rows["1210"]["debit"] == rows["1210"]["credit"] == 11500 and rows["1210"]["closing_debit"] == 0
    assert t["totals"]["debit"] == t["totals"]["credit"] == 40200
    assert t["totals"]["closing_debit"] == t["totals"]["closing_credit"] == 130700 and t["balanced"] is True


def test_10_account_statement(erp, books):
    s = erp["viewer"].get("/api/reports/ledger", params={"account": "1120"}).json()
    assert s["opening"] == 110000 and s["normal"] == "debit"
    assert [(x["date"], x["debit"], x["credit"], x["balance"]) for x in s["lines"]] == [
        ("2026-03-31", 0, 2000, 108000), ("2026-04-05", 11500, 0, 119500)]
    assert s["closing"] == 119500
    assert erp["viewer"].get("/api/reports/ledger", params={"account": "0000"}).status_code == 400


def test_11_vat_and_dashboard(erp, books):
    v = erp["viewer"].get("/api/reports/vat").json()
    assert (v["output_vat"], v["input_vat"], v["net_vat"]) == (1500, 1200, 300)
    d = erp["viewer"].get("/api/reports/dashboard").json()
    assert (d["revenue"], d["expenses"], d["net_profit"], d["cash"]) == (10000, 8000, 2000, 119500)
    assert (d["receivables"], d["payables"], d["vat_payable"], d["posted_entries"]) == (0, 9200, 300, 5)
    assert [m["month"] for m in d["monthly"]] == ["2026-01", "2026-02", "2026-03"] and d["drafts"] >= 1
    assert erp["viewer"].get("/api/reports/dashboard", params={"start": "2026-05-01", "end": "2026-04-01"}).status_code == 400


def test_12_reversal(erp, books):
    acct, approver = erp["acct"], erp["approver"]
    jid = books["March salaries"]
    assert acct.post(f"/api/journals/{jid}/reverse", json={"date": "2026-03-30"}).status_code == 400   # before the original
    assert acct.post(f"/api/journals/{books['draft']}/reverse", json={"date": "2026-04-01"}).status_code == 400   # drafts are edited
    r = acct.post(f"/api/journals/{jid}/reverse", json={"date": "2026-04-01"}).json()
    assert r["status"] == "draft" and r["source"] == "reversal" and r["reverses"]["id"] == jid
    assert [(x["account_code"], x["debit"], x["credit"]) for x in r["lines"]] == [("5210", 0, 2000), ("1120", 2000, 0)]
    assert acct.post(f"/api/journals/{jid}/reverse", json={"date": "2026-04-01"}).status_code == 400   # only once
    assert approver.post(f"/api/journals/{r['id']}/post").status_code == 200
    assert acct.get(f"/api/journals/{jid}").json()["status"] == "posted"        # the original never changes
    i = acct.get("/api/reports/income-statement").json()
    assert (i["total_expenses"], i["net_profit"]) == (0, 4000)


def test_13_index_has_security_headers():
    with TestClient(app) as c:
        r = c.get("/")
        assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]
        assert c.get("/api/accounts").status_code == 401
