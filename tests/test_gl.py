"""General ledger: chart of accounts, balanced journal entries, posting lock, attachments and dashboard figures."""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from audit_app.api import app
from tests.conftest import login


def _line(code, debit=0, credit=0, desc=None):
    return {"account_code": code, "debit": debit, "credit": credit, "description": desc}


@pytest.fixture(scope="module")
def gl_ctx():
    with TestClient(app) as c:
        login(c)
        eid = c.post("/api/engagements", json={"client_name": "GL Client", "financial_year": "2026",
                                               "fy_start": "2026-01-01", "fy_end": "2026-12-31"}).json()["id"]
        yield c, eid


@pytest.fixture(scope="module")
def approver(gl_ctx):
    """A second user who posts entries: the preparer (admin) may not post their own (maker-checker)."""
    c, _ = gl_ctx
    assert c.post("/api/users", json={"username": "gl_approver", "full_name": "Approver", "password": "Approver#1234",
                                      "role": "manager"}).status_code == 200
    with TestClient(app) as a:
        a.headers["Authorization"] = "Bearer " + a.post("/api/login", json={"username": "gl_approver",
                                                                            "password": "Approver#1234"}).json()["token"]
        yield a


def test_01_chart_is_empty_until_loaded(gl_ctx):
    c, eid = gl_ctx
    assert c.get(f"/api/engagements/{eid}/gl/accounts").json() == []
    r = c.post(f"/api/engagements/{eid}/gl/accounts/standard")
    assert r.status_code == 200 and r.json()["added"] == 20
    assert c.post(f"/api/engagements/{eid}/gl/accounts/standard").json()["added"] == 0   # idempotent
    codes = {a["code"]: a for a in c.get(f"/api/engagements/{eid}/gl/accounts").json()}
    assert codes["1120"]["subtype"] == "cash" and codes["1310"]["name_ar"] == "المخزون - بضاعة"


def test_02_account_validation(gl_ctx):
    c, eid = gl_ctx
    ok = {"code": "5610", "name": "Bank charges", "name_ar": "عمولات بنكية", "type": "expense"}
    assert c.post(f"/api/engagements/{eid}/gl/accounts", json=ok).status_code == 200
    assert c.post(f"/api/engagements/{eid}/gl/accounts", json=ok).status_code == 400            # duplicate code
    assert c.post(f"/api/engagements/{eid}/gl/accounts", json={**ok, "code": "9", "type": "income"}).status_code == 400


@pytest.mark.parametrize("lines, needle", [
    ([_line("1310", 100)], "at least two lines"),
    ([_line("1310", 100), _line("1120", credit=90)], "not balanced"),
    ([_line("1310", 100, 100), _line("1120", credit=0)], "either a debit or a credit"),
    ([_line("1310", 0, 0), _line("1120", credit=0)], "either a debit or a credit"),
    ([_line("1310", -5), _line("1120", credit=-5)], "negative"),
    ([_line("9999", 100), _line("1120", credit=100)], "not in the chart"),
])
def test_03_rejects_invalid_entries(gl_ctx, lines, needle):
    c, eid = gl_ctx
    r = c.post(f"/api/engagements/{eid}/gl/journals", json={"date": "2026-03-01", "description": "x", "lines": lines})
    assert r.status_code == 400 and needle in r.json()["detail"]


def test_04_draft_post_and_lock(gl_ctx, approver):
    c, eid = gl_ctx
    body = {"date": "2026-12-08", "description": "Purchases", "lines": [_line("1310", 5000, desc="Purchases"),
                                                                         _line("1120", credit=5000, desc="Purchases")]}
    j = c.post(f"/api/engagements/{eid}/gl/journals", json=body).json()
    assert j["status"] == "draft" and j["number"] == 1 and j["total_debit"] == j["total_credit"] == 5000
    assert j["lines"][0]["account_name_ar"] == "المخزون - بضاعة"
    # a draft does not count on the dashboard
    d = c.get(f"/api/engagements/{eid}/gl/dashboard").json()
    assert d["posted_entries"] == 0 and d["cash"] == 0 and d["drafts"] == 1
    # drafts can change
    body["lines"][0]["debit"] = body["lines"][1]["credit"] = 4000
    assert c.put(f"/api/engagements/{eid}/gl/journals/{j['id']}", json=body).json()["total_debit"] == 4000
    p = approver.post(f"/api/engagements/{eid}/gl/journals/{j['id']}/post").json()
    assert p["status"] == "posted" and p["posted_by"] == "gl_approver" and p["created_by"] == "admin"
    assert approver.post(f"/api/engagements/{eid}/gl/journals/{j['id']}/post").status_code == 409
    assert c.put(f"/api/engagements/{eid}/gl/journals/{j['id']}", json=body).status_code == 409
    log = c.get(f"/api/engagements/{eid}/audit-log").json()
    assert any(x["entity"] == "journal" and x["action"] == "post" for x in log)


def test_05_explanation_and_attachments_after_posting(gl_ctx):
    c, eid = gl_ctx
    jid = c.get(f"/api/engagements/{eid}/gl/journals").json()[0]["id"]
    j = c.put(f"/api/engagements/{eid}/gl/journals/{jid}/explanation", json={"text": "Goods bought for December sales"}).json()
    assert j["explanation"] == "Goods bought for December sales" and j["explanation_by"] == "admin"
    pdf = b"%PDF-1.4\n%test\n"
    r = c.post(f"/api/engagements/{eid}/gl/journals/{jid}/attachments", files={"file": ("bill.pdf", io.BytesIO(pdf), "application/pdf")})
    assert r.status_code == 200, r.text
    bad = c.post(f"/api/engagements/{eid}/gl/journals/{jid}/attachments", files={"file": ("bill.pdf", io.BytesIO(b"MZ..."), "application/pdf")})
    assert bad.status_code == 400
    exe = c.post(f"/api/engagements/{eid}/gl/journals/{jid}/attachments", files={"file": ("x.exe", io.BytesIO(b"MZ"), "application/octet-stream")})
    assert exe.status_code == 400
    att = c.get(f"/api/engagements/{eid}/gl/journals/{jid}").json()["attachments"]
    assert len(att) == 1
    assert c.get(f"/api/engagements/{eid}/gl/attachments/{att[0]['id']}").content == pdf


def test_06_dashboard_figures_come_from_posted_entries(gl_ctx, approver):
    c, eid = gl_ctx
    def post(d, desc, lines):
        j = c.post(f"/api/engagements/{eid}/gl/journals", json={"date": d, "description": desc, "lines": lines}).json()
        assert approver.post(f"/api/engagements/{eid}/gl/journals/{j['id']}/post").status_code == 200
    post("2026-02-10", "Credit sale", [_line("1210", 5750), _line("4110", credit=5000), _line("2210", credit=750)])
    post("2026-03-31", "Salaries", [_line("5210", 3000), _line("1120", credit=3000)])
    post("2025-12-31", "Opening capital", [_line("1120", 20000), _line("3110", credit=20000)])   # before the period
    d = c.get(f"/api/engagements/{eid}/gl/dashboard").json()
    assert (d["revenue"], d["expenses"], d["net_profit"]) == (5000, 3000, 2000)
    assert d["margin"] == 0.4 and d["posted_entries"] == 3          # Dec purchase + sale + salaries
    assert d["cash"] == 20000 - 4000 - 3000                          # balance includes the opening entry
    assert d["receivables"] == 5750 and d["vat_payable"] == 750 and d["payables"] == 0
    assert d["expenses_by_account"] == [{"code": "5210", "name": "Salaries and wages", "name_ar": "الرواتب والأجور", "amount": 3000}]
    assert [m["month"] for m in d["monthly"]] == ["2026-02", "2026-03"]   # the Dec purchase is balance-sheet only
    # a narrower period changes the income figures but not the balances at its end date
    q = c.get(f"/api/engagements/{eid}/gl/dashboard", params={"start": "2026-03-01", "end": "2026-03-31"}).json()
    assert (q["revenue"], q["expenses"], q["receivables"]) == (0, 3000, 5750) and q["margin"] is None
    assert c.get(f"/api/engagements/{eid}/gl/dashboard", params={"start": "2026-05-01", "end": "2026-04-01"}).status_code == 400


def test_07_viewer_cannot_change_the_ledger(gl_ctx):
    c, eid = gl_ctx
    assert c.post("/api/users", json={"username": "gl_viewer", "full_name": "Viewer", "password": "Viewer#1234",
                                      "role": "viewer"}).status_code == 200
    with TestClient(app) as v:
        tok = v.post("/api/login", json={"username": "gl_viewer", "password": "Viewer#1234"}).json()["token"]
        v.headers["Authorization"] = f"Bearer {tok}"
        assert v.get(f"/api/engagements/{eid}/gl/dashboard").status_code == 200
        r = v.post(f"/api/engagements/{eid}/gl/journals",
                   json={"date": "2026-01-05", "description": "x", "lines": [_line("1120", 1), _line("4110", credit=1)]})
        assert r.status_code == 403


def test_08_other_engagement_cannot_read_entry(gl_ctx):
    c, eid = gl_ctx
    other = c.post("/api/engagements", json={"client_name": "Other", "financial_year": "2026",
                                             "fy_start": "2026-01-01", "fy_end": "2026-12-31"}).json()["id"]
    jid = c.get(f"/api/engagements/{eid}/gl/journals").json()[0]["id"]
    assert c.get(f"/api/engagements/{other}/gl/journals/{jid}").status_code == 404


def test_09_preparer_cannot_post_own_entry(gl_ctx, approver):
    """Maker-checker: neither the creator nor anyone who changed the draft may post it."""
    c, eid = gl_ctx
    body = {"date": "2026-04-02", "description": "Rent", "lines": [_line("5310", 1000), _line("1120", credit=1000)]}
    j = c.post(f"/api/engagements/{eid}/gl/journals", json=body).json()
    assert j["preparers"] == ["admin"]
    r = c.post(f"/api/engagements/{eid}/gl/journals/{j['id']}/post")
    assert r.status_code == 403 and "Segregation of duties" in r.json()["detail"]
    assert c.get(f"/api/engagements/{eid}/gl/journals/{j['id']}").json()["status"] == "draft"
    # the approver changes the draft, so the approver becomes a preparer too and can no longer post it
    body["lines"][0]["debit"] = body["lines"][1]["credit"] = 1200
    assert approver.put(f"/api/engagements/{eid}/gl/journals/{j['id']}", json=body).status_code == 200
    assert approver.get(f"/api/engagements/{eid}/gl/journals/{j['id']}").json()["preparers"] == ["admin", "gl_approver"]
    assert approver.post(f"/api/engagements/{eid}/gl/journals/{j['id']}/post").status_code == 403
    assert c.post(f"/api/engagements/{eid}/gl/journals/{j['id']}/post").status_code == 403
    # a draft the approver did not touch is posted by the approver
    k = c.post(f"/api/engagements/{eid}/gl/journals", json={**body, "description": "Utilities"}).json()
    assert approver.post(f"/api/engagements/{eid}/gl/journals/{k['id']}/post").json()["posted_by"] == "gl_approver"
