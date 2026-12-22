"""Client onboarding & pricing app: volumes, pricing arithmetic, missing data, approvals, permissions, exports.
All rates below are test fixtures, not proposed prices."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

os.environ.setdefault("PRICING_DATA_DIR", tempfile.mkdtemp(prefix="pricing_test_"))
os.environ["PRICING_ADMIN_PASSWORD"] = "Admin#12345"

from fastapi.testclient import TestClient  # noqa: E402

from pricing_app import catalog as cat, config, db, pricing, questionnaire as qn, workload  # noqa: E402
from pricing_app.api import app  # noqa: E402

PW = "Passw0rd!x"
ANSWERS = {"sys_has": False, "sales_invoices": 300, "sales_credit_notes": 10, "sales_debit_notes": 0, "pos_has": False, "multi_branch": True,
           "purch_invoices": 100, "purch_expenses": 50, "purch_petty": 30, "bank_count": 2, "bank_transfers_has": True, "bank_transfers": 20,
           "card_has": False, "emp_total": 12, "emp_payroll": 10, "inv_has": False, "fa_has": False, "lease_has": False, "cash_has": True,
           "cash_receipts": 5, "cash_payments": 25, "je_count": 15, "backlog": True, "backlog_months": 6, "currencies": 1,
           "vat_registered": True, "vat_files": True, "vat_period": "quarterly"}
BANKS = [{"bank_name": "Bank A", "account_masked": "SA0000001234", "currency": "SAR", "incoming": 100, "outgoing": 150},
         {"bank_name": "Bank B", "account_masked": "5678", "currency": "SAR", "incoming": 40, "outgoing": 60}]
SERVICES = {"BOOKKEEPING": "monthly", "BANK_REC": "monthly", "PAYROLL": "monthly", "VAT": "quarterly", "CLEANUP": "one_time"}


class User:
    def __init__(self, c, name):
        self.c = c
        self.h = {"Authorization": "Bearer " + c.post("/api/login", json={"username": name, "password": "Admin#12345" if name == "admin" else PW}).json()["token"]}

    def __call__(self, method, url, expect=200, **kw):
        r = self.c.request(method, url, headers=self.h, **kw)
        assert r.status_code == expect, f"{method} {url} -> {r.status_code} {r.text[:600]}"
        return r if r.headers["content-type"] != "application/json" else r.json()


@pytest.fixture(scope="module")
def api():
    with TestClient(app) as c:
        admin = User(c, "admin")
        for role in ("manager", "accountant", "sales"):
            admin("POST", "/api/users", json={"username": role, "full_name": role.title(), "password": PW, "role": role})
        admin("POST", "/api/users", json={"username": "sales2", "full_name": "Sales Two", "password": PW, "role": "sales"})
        yield {"c": c, "admin": admin, **{r: User(c, r) for r in ("manager", "accountant", "sales", "sales2")}}


def fill(u, name, cr=None, answers=ANSWERS, services=SERVICES, banks=BANKS, **kw):
    act = u("GET", "/api/meta")["activities"][0]["id"]
    cid = u("POST", "/api/clients", json={"name": name, "cr_number": cr, "activity_id": act, "legal_type": "llc", "branches": 3, "contact": {"name": "Contact"}, **kw})["id"]
    u("PUT", f"/api/clients/{cid}/kyc", json={"answers": answers, "banks": banks})
    u("PUT", f"/api/clients/{cid}/services", json={k: {"required": True, "frequency": f} for k, f in services.items()})
    return cid


def upload(u, cid, kind):
    u("POST", f"/api/clients/{cid}/documents", data={"doc_type": kind}, files={"file": (f"{kind}.pdf", b"%PDF-1.4 test")})


def configure(admin):
    admin("PUT", "/api/config/settings", json={"min_monthly_fee": "500", "vat_rate": "15", "max_discount_pct": "20", "hourly_cost": "50", "target_margin_pct": "40",
                                               "validity_days": "30", "payment_terms_ar": "الدفع مقدمًا في بداية كل شهر", "payment_terms_en": "Monthly in advance"})
    admin("PUT", "/api/config/services", json={"BOOKKEEPING": {"fee": "1000", "fixed_hours": "4"}, "BANK_REC": {"fee": "200", "fixed_hours": "1"}, "PAYROLL": {"fee": "0", "fixed_hours": "0"},
                                               "VAT": {"fee": "900", "fixed_hours": "3"}, "CLEANUP": {"fee": "0", "fixed_hours": "0"}})
    drv = lambda code, tiers, unit=1, method="graduated", minutes="3": admin("PUT", f"/api/config/drivers/{code}", json={"method": method, "unit_size": unit, "minutes_per_unit": minutes, "tiers": tiers})
    drv("sales", [{"to_qty": 200, "rate": "2"}, {"to_qty": None, "rate": "1.5"}])
    drv("purchases", [{"to_qty": None, "rate": "3"}])
    drv("bank", [{"to_qty": 300, "rate": "80"}, {"to_qty": None, "rate": "60"}], unit=100, method="volume")
    for code, rate in (("cash", "1"), ("journals", "4"), ("bank_accounts", "50"), ("payroll", "25"), ("branches", "100")):
        drv(code, [{"to_qty": None, "rate": rate}])
    drv("cleanup", [{"to_qty": None, "rate": "700"}], minutes="600")
    cfg = admin("GET", "/api/config")
    levels = [{"level": l["level"], "min_score": l["min_score"], "hours_multiplier": "1", "price_multiplier": m} for l, m in zip(cfg["levels"], ("1", "1.1", "1.25", "1.5"))]
    admin("PUT", "/api/config/complexity", json={"factors": cfg["factors"], "levels": levels})


# ------------------------------------------------------------------------------------------ engine
def inputs(**kw):
    return {"client": {"branches": 3, "annual_revenue": None}, "answers": dict(ANSWERS), "banks": BANKS, "documents": {},
            "services": {k: {"required": True, "frequency": f} for k, f in SERVICES.items()}, **kw}


def test_volumes_count_each_movement_once():
    v = {k: x["volume"] for k, x in workload.volumes(inputs()).items()}
    assert v["sales"] == "310" and v["purchases"] == "150"      # petty cash is not in purchases
    assert v["cash"] == "35"                                    # 5 receipts + max(25 payments, 30 petty invoices)
    assert v["bank"] == "330"                                   # 350 gross - 20 transfers seen in two accounts
    assert v["branches"] == "2" and v["currencies"] == "0" and v["payroll"] == "10"


def test_peak_months_are_weighted():
    v = workload.volumes(inputs(answers={**ANSWERS, "sales_invoices_peak": 900, "sales_invoices_peak_months": 2}))
    assert v["sales"]["volume"] == "410"                        # (300*10 + 900*2)/12 + 10


@pytest.mark.parametrize("gone,driver", [("sales_credit_notes", "sales"), ("bank_transfers", "bank"), ("cash_has", "cash"), ("emp_payroll", "payroll")])
def test_missing_is_never_zero(gone, driver):
    i = inputs(answers={k: v for k, v in ANSWERS.items() if k != gone})
    assert workload.volumes(i)[driver]["volume"] is None
    assert any(m["field"] == gone and m["critical"] for m in workload.missing_inputs(i)[0])


def test_requested_alerts():
    def codes(services=SERVICES, drop=(), **a):
        i = inputs(answers={k: v for k, v in {**ANSWERS, **a}.items() if k not in drop}, services={k: {"required": True, "frequency": f} for k, f in services.items()})
        i["banks"] = [] if "banks" in drop else BANKS
        i["client"]["branches"] = None if "branches" in drop else 3
        return {x["code"] for x in workload.alerts(i, workload.volumes(i))}
    assert "BANK_NO_MOVEMENTS" in codes(drop=("banks",), bank_count=5)
    assert "PAYROLL_OWNER" in codes(services={"BOOKKEEPING": "monthly"}, emp_total=100)
    assert "PAYROLL_OWNER" not in codes(services={"BOOKKEEPING": "monthly"}, emp_total=100, payroll_by="internal")
    assert "INV_NO_SYSTEM" in codes(inv_has=True, inv_system=False)
    assert "VAT_PERIOD" in codes(drop=("vat_period",))
    assert "BOOKS_STALE" in codes(sys_has=True, sys_complete=False)
    assert "BRANCHES_MISSING" in codes(drop=("branches",))
    assert "BACKLOG_YEARS" in codes(backlog_months=30)
    assert "BANK_TRANSFERS" in codes(bank_transfers=200)


def test_tier_methods():
    tiers = [{"from_qty": 1, "to_qty": 100, "rate": "5"}, {"from_qty": 101, "to_qty": 300, "rate": "4"}]
    parts = lambda v, m: [(str(q), t["rate"]) for q, t in pricing.split_tiers(D(v), {"method": m, "tiers": tiers}) or []]
    assert parts(250, "graduated") == [("100", "5"), ("150", "4")]
    assert parts(250, "volume") == [("250", "4")]
    assert parts(100, "graduated") == [("100", "5")] and parts(100, "volume") == [("100", "5")]
    assert parts("100.5", "volume") == [("100.5", "4")]         # weighted volumes never fall between tiers
    assert parts(301, "graduated") == parts(301, "volume") == []


def test_questionnaire_definition():
    assert len(qn.BY_ID) == len(qn.QUESTIONS)
    for q in qn.QUESTIONS:
        assert q["en"] and q["ar"] and q["section"] in qn.SECTIONS and set(q["critical_for"]) <= set(cat.SERVICE_NAMES)
        assert all(p in qn.BY_ID for p, _ in q["when"])


# ---------------------------------------------------------------------------------------- workflow
def test_no_price_without_configuration(api):
    cid = fill(api["manager"], "Unpriced Co", "1010000001")
    api["manager"]("POST", f"/api/clients/{cid}/assessments")
    p = api["manager"]("GET", f"/api/clients/{cid}/pricing")["pricing"]
    assert p["totals"] is None and all(x["amount"] is None for x in p["lines"])
    needs = {m["en"] for m in p["missing"]}
    assert {"Minimum monthly fee", "VAT rate", "Fee for service: Monthly bookkeeping"} <= needs
    assert p["margin"] is None and p["hours"]["complete"] is False
    r = api["manager"]("POST", f"/api/clients/{cid}/quotes", 409, json={"language": "ar", "contract_months": 12})
    assert len(r["detail"]["items"]) > 5
    assert not api["manager"]("GET", "/api/quotes")


@pytest.fixture(scope="module")
def flow(api):
    """One client taken through the whole pipeline up to a signed contract."""
    admin, mgr, acc, sales = (api[k] for k in ("admin", "manager", "accountant", "sales"))
    configure(admin)
    cid = fill(acc, "شركة الاختبار التجارية", "1010000002")
    acc("POST", f"/api/clients/{cid}/kyc/complete")
    aid = acc("POST", f"/api/clients/{cid}/assessments")["id"]
    r = acc("POST", f"/api/assessments/{aid}/complete", 409)
    assert {i["en"] for i in r["detail"]["items"]} == {f"Required document missing: {x}" for x in ("Commercial registration", "VAT certificate", "Bank statements", "Payroll records")}
    for k in ("cr", "vat_cert", "bank_statements"):
        upload(acc, cid, k)
    acc("POST", f"/api/clients/{cid}/documents/waive", 403, data={"doc_type": "payroll_records", "reason": "none kept"})
    mgr("POST", f"/api/clients/{cid}/documents/waive", data={"doc_type": "payroll_records", "reason": "First payroll run"})
    acc("POST", f"/api/assessments/{aid}/complete")
    body = {"language": "both", "contract_months": 12, "discount_pct": "10"}
    r = mgr("POST", f"/api/clients/{cid}/quotes", 409, json=body)
    assert "The assessment has not been reviewed" in {i["en"] for i in r["detail"]["items"]}
    assert "Approval of the complexity scoring rules" in {i["en"] for i in r["detail"]["items"]}
    acc("POST", f"/api/assessments/{aid}/review", 403, json={"approve": True})
    mgr("POST", f"/api/assessments/{aid}/review", json={"approve": True, "note": "ok"})
    admin("POST", "/api/config/complexity/approve")
    mgr("POST", f"/api/clients/{cid}/quotes", 422, json={**body, "discount_pct": "25"})
    qid = mgr("POST", f"/api/clients/{cid}/quotes", json=body)["id"]
    return {"cid": cid, "aid": aid, "qid": qid}


def test_price_arithmetic(api, flow):
    q = api["manager"]("GET", f"/api/quotes/{flow['qid']}")
    t, amounts = q["totals"], {}
    for i in q["items"]:
        amounts[i["code"]] = amounts.get(i["code"], D(0)) + D(i["amount"])
    assert amounts == {"BOOKKEEPING": 1000, "BANK_REC": 200, "PAYROLL": 0, "VAT": 300, "CLEANUP": 0, "sales": D("565"), "purchases": 450, "cash": 35,
                       "journals": 60, "bank": 198, "bank_accounts": 100, "payroll": 250, "branches": 200, "cleanup": 4200}
    # 310+150+35+15+330 = 840 transactions -> 4; payroll 10 -> 1; branches 3 -> 1; backlog -> 2 => 8 = medium (x1.1)
    assert q["level"] == "medium"
    assert D(t["subtotal"]) == 3058 and D(t["after_multiplier"]) == D("3363.80") and D(t["discount"]) == D("336.38")
    assert D(t["monthly_fee"]) == D("3027.42") and D(t["compliance"]) == 300        # VAT filing 900 x 4 / 12, not multiplied or discounted
    assert D(t["monthly_vat"]) == D("499.11") and D(t["monthly_total"]) == D("3826.53")
    assert D(t["one_time_cleanup"]) == 4200 and D(t["one_time_total"]) == 4830
    assert D(q["contract_total"]) == D("3826.53") * 12 + 4830
    # hours: (310+150+35+15+330+2+10+2) x 3 min = 42.7; fixed 4+1+0+1 (VAT quarterly 3h) ; cost x 50; margin 40 %
    m = q["margin"]
    assert D(m["hours"]) == D("48.70") and D(m["cost"]) == D("2435") and D(m["recommended_fee"]) == D("4058.33") and m["below_target"] is True


def test_minimum_fee_applies(flow):
    cfg = pricing.config()
    cfg["settings"]["min_monthly_fee"] = "5000"
    res = db.load(db.q1("SELECT result FROM assessments WHERE id=?", (flow["aid"],))["result"])
    sv = {k: {"frequency": f} for k, f in SERVICES.items()}
    t = pricing.compute(res["volumes"], sv, "medium", cfg, "10")["totals"]
    assert t["minimum_applied"] and D(t["monthly_fee"]) == 5000 and D(t["monthly_net"]) == 5300
    only = pricing.compute(res["volumes"], {"VAT": {"frequency": "quarterly"}}, "medium", cfg)["totals"]
    assert D(only["monthly_net"]) == 300 and not only["minimum_applied"]            # services that were not requested cost nothing


def test_approval_and_contract(api, flow):
    admin, mgr, sales, qid, cid = api["admin"], api["manager"], api["sales"], flow["qid"], flow["cid"]
    mgr("POST", f"/api/quotes/{qid}/submit", 409)                                    # lines not reviewed yet
    ids = [i["id"] for i in mgr("GET", f"/api/quotes/{qid}")["items"]]
    mgr("POST", f"/api/quotes/{qid}/items", json={"ids": ids, "reviewed": True})
    mgr("POST", f"/api/quotes/{qid}/send", 409)
    mgr("POST", f"/api/quotes/{qid}/submit")
    mgr("POST", f"/api/quotes/{qid}/approve", 403, json={"approve": True})
    # a later price change blocks approval of the old draft
    admin("PUT", "/api/config/settings", json={"min_monthly_fee": "9000"})
    admin("POST", f"/api/quotes/{qid}/approve", 409, json={"approve": True})
    admin("PUT", "/api/config/settings", json={"min_monthly_fee": "500"})
    admin("POST", f"/api/quotes/{qid}/approve", json={"approve": True})
    sales("GET", f"/api/quotes/{qid}", 404)                                          # not this salesperson's client
    mgr("PUT", f"/api/clients/{cid}", json={"assigned_to": sales("GET", "/api/me")["id"]})
    assert "margin" not in sales("GET", f"/api/quotes/{qid}")
    sales("POST", f"/api/quotes/{qid}/send")
    before = mgr("GET", f"/api/quotes/{qid}")
    admin("PUT", "/api/config/services", json={"BOOKKEEPING": {"fee": "9999", "fixed_hours": "4"}})
    after = mgr("GET", f"/api/quotes/{qid}")
    assert after["totals"] == before["totals"] and after["items"] == before["items"]  # issued quotes never change
    admin("PUT", "/api/config/services", json={"BOOKKEEPING": {"fee": "1000", "fixed_hours": "4"}})
    sales("POST", f"/api/quotes/{qid}/decision", 422, json={"accepted": True})
    sales("POST", f"/api/quotes/{qid}/decision", json={"accepted": True, "start_date": date.today().isoformat()})
    assert mgr("GET", f"/api/clients/{cid}")["client"]["status"] == "contract_signed"
    assert D(mgr("GET", "/api/dashboard")["kpis"]["mrr"]) == 0                        # signed but not active yet
    mgr("POST", f"/api/clients/{cid}/status", json={"status": "active"})
    d = mgr("GET", "/api/dashboard")
    assert D(d["kpis"]["mrr"]) == D("3327.42") and d["kpis"]["active"] == 1 and D(d["kpis"]["hours"]) == D("48.7")
    assert d["fee_hours"][0]["id"] == cid
    admin("DELETE", f"/api/clients/{cid}", 409)


def test_preparer_cannot_approve(api):
    admin = api["admin"]
    cid = fill(admin, "Solo Admin Co", "1010000003", services={"BOOKKEEPING": "monthly"}, answers={**ANSWERS, "vat_registered": False})
    for k in ("cr", "bank_statements"):
        upload(admin, cid, k)
    aid = admin("POST", f"/api/clients/{cid}/assessments")["id"]
    admin("PUT", f"/api/assessments/{aid}/override", 422, json={"driver": "sales", "volume": "400"})
    admin("PUT", f"/api/assessments/{aid}/override", json={"driver": "sales", "volume": "400", "reason": "Per sampled statements"})
    admin("POST", f"/api/assessments/{aid}/complete")
    admin("POST", f"/api/assessments/{aid}/review", 422, json={"approve": True})      # alerts are open: note needed
    admin("POST", f"/api/assessments/{aid}/review", json={"approve": True, "note": "Backlog handled by client"})
    qid = admin("POST", f"/api/clients/{cid}/quotes", json={"language": "ar", "contract_months": 6})["id"]
    q = admin("GET", f"/api/quotes/{qid}")
    assert sum(D(i["volume"]) for i in q["items"] if i["code"] == "sales") == 400
    assert not {"VAT", "payroll", "bank_accounts"} & {i["code"] for i in q["items"]}
    admin("POST", f"/api/quotes/{qid}/items", json={"ids": [i["id"] for i in q["items"]], "reviewed": True})
    admin("PUT", f"/api/clients/{cid}/kyc", json={"answers": {"je_count": 90}})
    admin("POST", f"/api/quotes/{qid}/submit", 409)                                   # client data changed: re-assess
    admin("PUT", f"/api/clients/{cid}/kyc", json={"answers": {"je_count": 15}})
    admin("POST", f"/api/quotes/{qid}/submit")
    admin("POST", f"/api/quotes/{qid}/approve", 403, json={"approve": True})
    admin("POST", f"/api/quotes/{qid}/withdraw", json={"note": "test"})


def test_duplicates_validation_and_scope(api):
    sales, sales2, acc = api["sales"], api["sales2"], api["accountant"]
    cid = sales("POST", "/api/clients", json={"name": "Al-Noor Trading", "cr_number": "1010000009"})["id"]
    sales2("POST", "/api/clients", 409, json={"name": "Other", "cr_number": "1010000009"})
    sales2("POST", "/api/clients", 409, json={"name": "al noor TRADING"})
    sales("POST", "/api/clients", 422, json={"name": "X", "cr_number": "123"})
    for u in (sales2, acc):
        u("GET", f"/api/clients/{cid}", 404)
        assert cid not in [c["id"] for c in u("GET", "/api/clients")]
    sales("PUT", f"/api/clients/{cid}/kyc", 403, json={"answers": {}})
    for url in ("/api/config", "/api/users", "/api/audit"):
        for u in (sales, acc, api["manager"]):
            u("GET", url, 403)
    acc("GET", "/api/quotes", 403)
    assert "mrr" not in acc("GET", "/api/dashboard")["kpis"]
    sales("GET", f"/api/clients/{cid}/pricing", 403)
    assert api["c"].get("/api/clients").status_code == 401


def test_client_link(api):
    c, sales = api["c"], api["sales"]
    cid = sales("POST", "/api/clients", json={"name": "Link Client"})["id"]
    old = sales("POST", f"/api/clients/{cid}/link")["token"]
    tok = sales("POST", f"/api/clients/{cid}/link")["token"]
    h = {"X-Link-Token": tok}
    assert c.get("/api/public/questionnaire", headers={"X-Link-Token": old}).status_code == 404
    assert c.get("/api/public/questionnaire").status_code == 404
    assert c.get("/api/public/questionnaire", headers=h).json()["client"] == "Link Client"
    assert c.put("/api/public/questionnaire", headers=h, json={"answers": {"sales_invoices": -1}}).status_code == 422
    assert c.put("/api/public/questionnaire", headers=h, json={"answers": {"sales_invoices": 0, "pos_has": False}, "banks": BANKS}).status_code == 200
    k = sales("GET", f"/api/clients/{cid}/kyc")
    assert k["answers"] == {"sales_invoices": 0, "pos_has": False} and k["banks"][0]["account_masked"] == "****1234"
    assert c.post("/api/public/questionnaire/submit", headers=h).status_code == 200
    assert c.put("/api/public/questionnaire", headers=h, json={"answers": {}}).status_code == 410
    assert tok not in str(db.q("SELECT * FROM questionnaire_links"))


def test_documents(api):
    u = api["manager"]
    cid = u("POST", "/api/clients", json={"name": "Doc Client"})["id"]
    u("POST", f"/api/clients/{cid}/documents", 400, data={"doc_type": "cr"}, files={"file": ("x.pdf", b"<html>")})
    u("POST", f"/api/clients/{cid}/documents", 400, data={"doc_type": "cr"}, files={"file": ("x.html", b"<html>")})
    upload(u, cid, "cr")
    did = u("GET", f"/api/clients/{cid}/documents")["files"][0]["id"]
    assert u("GET", f"/api/documents/{did}/file").content == b"%PDF-1.4 test"
    api["sales"]("GET", f"/api/documents/{did}/file", 404)


def test_complexity_edit_clears_approval(api, flow):
    admin = api["admin"]
    cfg = admin("GET", "/api/config")
    assert cfg["complexity_approved"]["by"] == "admin"
    levels = [{k: l[k] for k in ("level", "min_score", "price_multiplier", "hours_multiplier")} for l in cfg["levels"]]
    admin("PUT", "/api/config/complexity", json={"factors": cfg["factors"], "levels": levels})
    assert admin("GET", "/api/config")["complexity_approved"]
    admin("PUT", "/api/config/complexity", json={"factors": cfg["factors"][1:], "levels": levels})
    assert admin("GET", "/api/config")["complexity_approved"] is None
    admin("PUT", "/api/config/complexity", json={"factors": cfg["factors"], "levels": levels})
    admin("PUT", "/api/config/drivers/sales", 422, json={"method": "volume", "unit_size": 1, "tiers": [{"to_qty": 100, "rate": "1"}, {"to_qty": 50, "rate": "2"}]})


def test_audit_trail(api, flow):
    rows = api["admin"]("GET", f"/api/audit?client_id={flow['cid']}")
    assert {"العميل: إنشاء", "الاستبيان: تعديل إجابة", "التقييم: اعتماد", "عرض السعر: معتمد", "العقد: إنشاء"} <= {r["action"] for r in rows}
    assert all(r["ts"] and r["user"] for r in rows)
    with pytest.raises(Exception, match="append-only"):
        with db.tx() as c:
            c.execute("DELETE FROM audit_logs")


def test_audit_trail_reads_in_one_language(api, flow):
    """Stored codes are worded in the reader's language, on screen, in the search and in the Excel export."""
    from openpyxl import load_workbook
    admin = api["admin"]
    words = lambda lang: " ".join(f"{r['action']} {r['field']}" for r in admin("GET", f"/api/audit?lang={lang}"))
    ar, en = words("ar"), words("en")
    assert not set(re.findall(r"[A-Za-z_]{2,}", ar)) - {"POS", "WHT", "SKUs", "IFRS", "Credit", "Debit", "Notes"}
    assert not re.search(r"[\u0600-\u06ff]|\w_\w", en)
    assert admin("GET", "/api/audit?search=اعتماد") and admin("GET", "/api/audit?search=approved&lang=en")
    for lang, title, head in (("ar", "سجل التدقيق", "المستخدم"), ("en", "Audit trail", "User")):
        ws = load_workbook(io.BytesIO(admin("GET", f"/api/reports/audit.xlsx?lang={lang}").content)).active
        assert ws.title == title and ws["B1"].value == head


def test_messages_are_not_mixed(api):
    d = api["admin"]("POST", "/api/users", 422, json={"username": "x", "full_name": "x", "password": PW, "role": "sales"})["detail"]
    assert (d["en"], d["ar"]) == ("Invalid value: Username", "قيمة غير صحيحة: اسم المستخدم")
    api["sales"]("PUT", "/api/me", json={"full_name": "Sara"})
    assert api["sales"]("GET", "/api/me")["full_name"] == "Sara"


# ----------------------------------------------------------------------------------------- exports
def test_pdf_and_excel(api, flow, tmp_path):
    from openpyxl import load_workbook
    mgr, qid = api["manager"], flow["qid"]
    pdf = mgr("GET", f"/api/quotes/{qid}/pdf").content
    assert pdf.startswith(b"%PDF") and len(pdf) > 20_000
    assert mgr("GET", f"/api/assessments/{flow['aid']}/pdf?lang=ar").content.startswith(b"%PDF")
    assert mgr("GET", f"/api/assessments/{flow['aid']}/pdf?lang=en").content.startswith(b"%PDF")
    f = tmp_path / "q.xlsx"
    f.write_bytes(mgr("GET", f"/api/quotes/{qid}/xlsx?lang=en").content)
    ws = load_workbook(f).active
    assert sum(isinstance(c.value, str) and c.value.startswith("=") for r in ws for c in r) > 15
    if not shutil.which("soffice"):
        pytest.skip("LibreOffice not installed")
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/lo", "--headless", "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir", str(tmp_path / "o"), str(f)], check=True, capture_output=True, timeout=120)
    vals = {r[1].value: r[5].value for r in load_workbook(tmp_path / "o" / "q.xlsx", data_only=True).active.iter_rows(min_row=5)}
    q = mgr("GET", f"/api/quotes/{qid}")
    assert round(vals["Monthly total including VAT"], 2) == float(q["monthly_total"]) and round(vals["Total contract value"], 2) == float(q["contract_total"])


def test_excel_text_is_never_a_formula(api):
    from openpyxl import load_workbook
    api["manager"]("POST", "/api/clients", json={"name": '=HYPERLINK("http://x","y")'})
    ws = load_workbook(io.BytesIO(api["manager"]("GET", "/api/reports/clients.xlsx").content)).active
    assert all(c.data_type != "f" for r in ws for c in r)


def test_ui_strings_are_bilingual():
    """Every t('key') used in the UI has an English and an Arabic text."""
    import json
    import re
    js = Path(config.BASE_DIR / "static")
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    out = subprocess.run([node, "-e", f"global.window={{}};require({json.dumps(str(js / 'i18n.js'))});console.log(JSON.stringify(window.I18N))"], capture_output=True, text=True, check=True)
    table = json.loads(out.stdout)
    assert all(len(v) == 2 and all(v) for v in table.values())
    used = set()
    for f in js.glob("*.js"):
        used |= set(re.findall(r"\bt\('([\w.]+)'\)", f.read_text(encoding="utf-8")))
    assert used and not used - set(table)


# -------------------------------------------------------------------------------------- deployment
def test_public_surface_and_logo(api):
    c = api["c"]
    assert c.get("/healthz").json() == {"ok": True}
    assert c.get("/docs").status_code == c.get("/openapi.json").status_code == 404   # the API description is not public
    assert c.get("/static/logo.png").status_code == 200
    assert (config.UPLOAD_DIR / db.q1("SELECT value FROM pricing_config WHERE key='logo_path'")["value"]).is_file()


def test_backup_and_restore(api, tmp_path, monkeypatch):
    from pricing_app import backup
    cid = fill(api["manager"], "Backup Co", "1010000088")
    upload(api["manager"], cid, "cr")
    files = {p.relative_to(config.UPLOAD_DIR) for p in config.UPLOAD_DIR.rglob("*") if p.is_file()}
    first = backup.create(tmp_path / "b", keep=1)
    second = backup.create(tmp_path / "b", keep=1)
    assert not first.exists() and second.exists() and len(list((tmp_path / "b").iterdir())) == 1
    with pytest.raises(SystemExit):
        backup.restore(second)                                                       # never over existing data
    new = tmp_path / "restored"
    (new / "uploads").mkdir(parents=True)
    for k, v in (("DATA_DIR", new), ("UPLOAD_DIR", new / "uploads"), ("DB_PATH", new / "pricing.db")):
        monkeypatch.setattr(config, k, v)
    backup.restore(second)
    c = db._connect()
    assert c.execute("SELECT name FROM clients WHERE id=?", (cid,)).fetchone()[0] == "Backup Co"
    c.close()
    assert {p.relative_to(new / "uploads") for p in (new / "uploads").rglob("*") if p.is_file()} == files
