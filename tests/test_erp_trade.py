"""Masar ERP sales and purchases: customers and suppliers, invoices with VAT categories, credit notes, receipts and
payments with allocations, maker-checker posting, the generated journal entries, party statements and aging.
The module runs on its own empty database, and every expected figure is worked out by hand in the comments."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from erp_app import config
from erp_app.api import app

PW = {"admin": "Admin#12345", "acct": "Account#1234", "approver": "Approver#1234", "viewer": "Viewer#12345"}
ST = {}   # ids shared between the ordered tests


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
    tmp = Path(tempfile.mkdtemp(prefix="erp_trade_"))
    config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH = tmp, tmp / "attachments", tmp / "erp.db"
    admin = _client("admin")
    for u, role in (("acct", "accountant"), ("approver", "financial_manager"), ("viewer", "viewer")):
        assert admin.post("/api/users", json={"username": u, "full_name": u.title(), "password": PW[u], "role": role}).status_code == 200
    assert admin.put("/api/company", json={"name": "Trade Test Co.", "name_ar": "شركة اختبار", "fy_start": "2026-01-01",
                                           "fy_end": "2026-12-31"}).status_code == 200
    cs = {"admin": admin, **{u: _client(u) for u in ("acct", "approver", "viewer")}}
    yield cs
    for c in cs.values():
        c.__exit__(None, None, None)
    config.DATA_DIR, config.UPLOAD_DIR, config.DB_PATH = saved


def _ln(desc, qty, price, code, cat="S"):
    return {"description": desc, "quantity": qty, "unit_price": price, "account_code": code, "vat_category": cat}


def _jlines(c, jid):
    j = c.get(f"/api/journals/{jid}").json()
    return j, sorted((x["account_code"], x["debit"], x["credit"]) for x in j["lines"])


def test_01_documents_need_the_chart(erp):
    acct = erp["acct"]
    r = acct.post("/api/parties/customer", json={"name": "Al Noor Trading", "name_ar": "النور للتجارة", "vat_number": "310000000000003"})
    ST["cust"] = r.json()["id"]
    inv = acct.post("/api/invoices", json={"doc_type": "sales", "party_id": ST["cust"], "date": "2026-03-01",
                                           "lines": [_ln("x", 1, 100, "4110")]})
    assert inv.status_code == 400                                   # chart of accounts is still empty
    assert acct.post("/api/accounts/standard").json()["added"] == 23


def test_02_parties(erp):
    acct, viewer = erp["acct"], erp["viewer"]
    base = {"name": "Gulf Supplies", "name_ar": "الخليج للتوريدات"}
    assert viewer.post("/api/parties/supplier", json=base).status_code == 403
    assert acct.post("/api/parties/supplier", json={**base, "vat_number": "123456789012345"}).status_code == 400
    assert acct.post("/api/parties/supplier", json={**base, "cr_number": "12"}).status_code == 400
    assert acct.post("/api/parties/supplier", json={**base, "name_ar": ""}).status_code == 400
    assert acct.post("/api/parties/vendor", json=base).status_code == 404
    ST["supp"] = acct.post("/api/parties/supplier", json={**base, "vat_number": "300000000000003"}).json()["id"]
    ST["cust2"] = acct.post("/api/parties/customer", json={"name": "Other", "name_ar": "عميل آخر"}).json()["id"]
    assert [p["name"] for p in acct.get("/api/parties/supplier").json()] == ["Gulf Supplies"]


def test_03_sales_invoice_validation_and_rounding(erp):
    acct = erp["acct"]
    body = {"doc_type": "sales", "party_id": ST["cust"], "date": "2026-03-01", "due_date": "2026-03-31"}
    for bad in ([_ln("x", 1, 100, "5310")],      # an expense account on a sales invoice
                [_ln("x", 1, 100, "1210")],      # the receivable control account
                [_ln("x", 0, 100, "4110")],      # zero quantity
                [_ln("x", 1, -5, "4110")],       # negative price
                [_ln("x", 1, 100, "4110", "X")],  # unknown VAT category
                []):
        assert acct.post("/api/invoices", json={**body, "lines": bad}).status_code == 400, bad
    assert acct.post("/api/invoices", json={**body, "party_id": ST["supp"], "lines": [_ln("x", 1, 1, "4110")]}).status_code == 400
    assert acct.post("/api/invoices", json={**body, "due_date": "2026-02-01", "lines": [_ln("x", 1, 1, "4110")]}).status_code == 400
    # 3 x 33.33 = 99.99; VAT 15 % = 14.9985 -> 15.00 (half up)
    d = acct.post("/api/invoices", json={**body, "lines": [_ln("rounding", 3, 33.33, "4110")]}).json()
    assert (d["subtotal"], d["vat"], d["total"], d["number"]) == (99.99, 15.0, 114.99, None)
    assert acct.delete(f"/api/invoices/{d['id']}").json() == {"ok": True}
    assert acct.get(f"/api/invoices/{d['id']}").status_code == 404


def test_04_post_sales_invoice_maker_checker(erp):
    acct, approver, admin = erp["acct"], erp["approver"], erp["admin"]
    # invoice 1: 2 x 5,000 standard (VAT 1,500) + 2,000 zero-rated -> 12,000 + 1,500 = 13,500
    inv = acct.post("/api/invoices", json={"doc_type": "sales", "party_id": ST["cust"], "date": "2026-03-01", "due_date": "2026-03-31",
                                           "lines": [_ln("Consulting", 2, 5000, "4110"), _ln("Export service", 1, 2000, "4210", "Z")]}).json()
    assert (inv["subtotal"], inv["vat"], inv["total"]) == (12000, 1500, 13500)
    assert acct.post(f"/api/invoices/{inv['id']}/post").status_code == 403        # accountant cannot post
    r = approver.post(f"/api/invoices/{inv['id']}/post")
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["status"] == "posted" and inv["number"] == 1 and inv["outstanding"] == 13500
    j, lines = _jlines(approver, inv["journal_id"])
    assert j["status"] == "posted" and j["source"] == "sales_invoice" and j["created_by"] == "acct" and j["posted_by"] == "approver"
    assert lines == [("1210", 13500, 0), ("2210", 0, 1500), ("4110", 0, 10000), ("4210", 0, 2000)]
    assert j["document"] == {"kind": "invoice", "id": inv["id"], "type": "sales", "number": 1}
    ST["inv1"] = inv["id"]
    assert acct.put(f"/api/invoices/{inv['id']}", json={"doc_type": "sales", "party_id": ST["cust"], "date": "2026-03-01",
                                                         "lines": [_ln("x", 1, 1, "4110")]}).status_code == 409
    assert acct.delete(f"/api/invoices/{inv['id']}").status_code == 409
    assert approver.post(f"/api/journals/{inv['journal_id']}/reverse", json={"date": "2026-03-02"}).status_code == 400

    # invoice 2: 4,000 + 600 VAT = 4,600; the approver changes the draft, so only someone else may post it
    inv2 = acct.post("/api/invoices", json={"doc_type": "sales", "party_id": ST["cust"], "date": "2026-04-10", "due_date": "2026-05-10",
                                            "lines": [_ln("Training", 1, 3000, "4110")]}).json()
    upd = approver.put(f"/api/invoices/{inv2['id']}", json={"doc_type": "sales", "party_id": ST["cust"], "date": "2026-04-10",
                                                           "due_date": "2026-05-10", "lines": [_ln("Training", 1, 4000, "4110")]}).json()
    assert upd["total"] == 4600 and upd["preparers"] == ["acct", "approver"]
    assert approver.post(f"/api/invoices/{inv2['id']}/post").status_code == 403
    assert admin.post(f"/api/invoices/{inv2['id']}/post").json()["number"] == 2
    ST["inv2"] = inv2["id"]


def test_05_credit_note(erp):
    acct, approver = erp["acct"], erp["approver"]
    base = {"doc_type": "sales_credit", "party_id": ST["cust"], "original_id": ST["inv1"], "date": "2026-03-15"}
    assert acct.post("/api/invoices", json={**base, "original_id": None, "lines": [_ln("x", 1, 1, "4110")]}).status_code == 400
    assert acct.post("/api/invoices", json={**base, "party_id": ST["cust2"], "lines": [_ln("x", 1, 1, "4110")]}).status_code == 400
    assert acct.post("/api/invoices", json={**base, "date": "2026-02-28", "lines": [_ln("x", 1, 1, "4110")]}).status_code == 400
    big = acct.post("/api/invoices", json={**base, "lines": [_ln("too much", 1, 20000, "4110")]}).json()   # 23,000 > 13,500
    r = approver.post(f"/api/invoices/{big['id']}/post")
    assert r.status_code == 400 and "outstanding" in r.json()["detail"]
    acct.delete(f"/api/invoices/{big['id']}")
    # discount 1,000 + 150 VAT = 1,150 -> invoice 1 outstanding 12,350
    cn = acct.post("/api/invoices", json={**base, "lines": [_ln("Discount", 1, 1000, "4110")]}).json()
    cn = approver.post(f"/api/invoices/{cn['id']}/post").json()
    assert cn["number"] == 1 and cn["total"] == 1150
    _, lines = _jlines(approver, cn["journal_id"])
    assert lines == [("1210", 0, 1150), ("2210", 150, 0), ("4110", 1000, 0)]
    assert acct.get(f"/api/invoices/{ST['inv1']}").json()["outstanding"] == 12350


def test_06_receipt_with_allocations(erp):
    acct, approver = erp["acct"], erp["approver"]
    base = {"kind": "receipt", "party_id": ST["cust"], "date": "2026-04-20", "amount": 15000, "cash_account": "1120"}
    assert acct.post("/api/payments", json={**base, "cash_account": "4110"}).status_code == 400
    assert acct.post("/api/payments", json={**base, "allocations": [{"invoice_id": ST["inv1"], "amount": 13000}]}).status_code == 400
    assert acct.post("/api/payments", json={**base, "amount": 1000, "allocations": [{"invoice_id": ST["inv2"], "amount": 2000}]}).status_code == 400
    assert acct.post("/api/payments", json={**base, "date": "2026-04-01", "allocations": [{"invoice_id": ST["inv2"], "amount": 100}]}).status_code == 400
    assert [r["id"] for r in acct.get(f"/api/invoices/open?party_id={ST['cust']}").json()] == [ST["inv2"], ST["inv1"]]
    # 15,000 received: 12,350 to invoice 1, 2,000 to invoice 2, 650 left as an advance
    pm = acct.post("/api/payments", json={**base, "reference": "TRF-1", "allocations": [{"invoice_id": ST["inv1"], "amount": 12350},
                                                                                          {"invoice_id": ST["inv2"], "amount": 2000}]}).json()
    assert pm["unallocated"] == 650 and pm["number"] is None
    assert acct.post(f"/api/payments/{pm['id']}/post").status_code == 403
    pm = approver.post(f"/api/payments/{pm['id']}/post").json()
    assert pm["status"] == "posted" and pm["number"] == 1
    _, lines = _jlines(approver, pm["journal_id"])
    assert lines == [("1120", 15000, 0), ("1210", 0, 15000)]
    assert acct.get(f"/api/invoices/{ST['inv1']}").json()["outstanding"] == 0
    assert acct.get(f"/api/invoices/{ST['inv2']}").json()["outstanding"] == 2600
    assert {p["id"]: p["balance"] for p in acct.get("/api/parties/customer").json()}[ST["cust"]] == 1950   # 13,500+4,600-1,150-15,000


def test_07_purchases(erp):
    acct, approver = erp["acct"], erp["approver"]
    base = {"doc_type": "purchase", "party_id": ST["supp"], "date": "2026-02-05", "due_date": "2026-03-07"}
    lines = [_ln("Goods", 10, 800, "1310"), _ln("Rent", 1, 3000, "5310", "E")]
    assert acct.post("/api/invoices", json={**base, "lines": lines}).status_code == 400                       # supplier's number missing
    assert acct.post("/api/invoices", json={**base, "supplier_ref": "A", "lines": [_ln("x", 1, 1, "1120")]}).status_code == 400
    assert acct.post("/api/invoices", json={**base, "supplier_ref": "A", "lines": [_ln("x", 1, 1, "4110")]}).status_code == 400
    # 8,000 standard (VAT 1,200) + 3,000 exempt -> 11,000 + 1,200 = 12,200
    pi = acct.post("/api/invoices", json={**base, "supplier_ref": "INV-778", "lines": lines}).json()
    assert (pi["subtotal"], pi["vat"], pi["total"]) == (11000, 1200, 12200)
    assert acct.post("/api/invoices", json={**base, "supplier_ref": "INV-778", "lines": lines}).status_code == 400   # recorded twice
    pi = approver.post(f"/api/invoices/{pi['id']}/post").json()
    _, jl = _jlines(approver, pi["journal_id"])
    assert jl == [("1310", 8000, 0), ("1410", 1200, 0), ("2110", 0, 12200), ("5310", 3000, 0)]
    ST["pi"] = pi["id"]
    # supplier credit note: 1 unit returned, 800 + 120 = 920
    pc = acct.post("/api/invoices", json={"doc_type": "purchase_credit", "party_id": ST["supp"], "original_id": pi["id"], "date": "2026-02-20",
                                          "supplier_ref": "CN-12", "lines": [_ln("Return", 1, 800, "1310")]}).json()
    pc = approver.post(f"/api/invoices/{pc['id']}/post").json()
    _, jl = _jlines(approver, pc["journal_id"])
    assert jl == [("1310", 0, 800), ("1410", 0, 120), ("2110", 920, 0)]
    # payment of 5,000 -> outstanding 12,200 - 920 - 5,000 = 6,280
    pv = acct.post("/api/payments", json={"kind": "payment", "party_id": ST["supp"], "date": "2026-03-01", "amount": 5000,
                                          "cash_account": "1120", "allocations": [{"invoice_id": pi["id"], "amount": 5000}]}).json()
    pv = approver.post(f"/api/payments/{pv['id']}/post").json()
    _, jl = _jlines(approver, pv["journal_id"])
    assert jl == [("1120", 0, 5000), ("2110", 5000, 0)]
    assert acct.get(f"/api/invoices/{pi['id']}").json()["outstanding"] == 6280


def test_08_statement_and_aging(erp):
    acct = erp["acct"]
    st = acct.get(f"/api/parties/customer/{ST['cust']}/statement?start=2026-01-01&end=2026-12-31").json()
    assert [(x["ref"], x["debit"], x["credit"], x["balance"]) for x in st["lines"]] == [
        ("SI-000001", 13500, 0, 13500), ("SC-000001", 0, 1150, 12350), ("SI-000002", 4600, 0, 16950), ("RV-000001", 0, 15000, 1950)]
    assert st["opening"] == 0 and st["closing"] == 1950
    st = acct.get(f"/api/parties/customer/{ST['cust']}/statement?start=2026-04-01&end=2026-12-31").json()
    assert st["opening"] == 12350 and len(st["lines"]) == 2

    # 30 June: invoice 2 (due 10 May, 51 days) 2,600 less the 650 advance = 1,950 = account 1210
    ag = acct.get("/api/reports/aging?kind=customer&as_of=2026-06-30").json()
    row = ag["rows"][0]
    assert (row["d31_60"], row["unallocated"], row["total"]) == (2600, -650, 1950)
    assert ag["control_balance"] == 1950 and ag["reconciled"] and ag["difference"] == 0
    # 15 April: invoice 1 (due 31 March, 15 days) 12,350 and invoice 2 current 4,600; the receipt is later
    ag = acct.get("/api/reports/aging?kind=customer&as_of=2026-04-15").json()
    row = ag["rows"][0]
    assert (row["d1_30"], row["current"], row["total"]) == (12350, 4600, 16950) and ag["reconciled"]
    # suppliers on 30 June: due 7 March, 115 days -> over 90
    ag = acct.get("/api/reports/aging?kind=supplier&as_of=2026-06-30").json()
    assert ag["rows"][0]["d90_plus"] == 6280 and ag["control_balance"] == 6280 and ag["reconciled"]


def test_09_reports_follow_the_documents(erp):
    acct = erp["acct"]
    vat = acct.get("/api/reports/vat").json()
    assert (vat["output_vat"], vat["input_vat"], vat["net_vat"]) == (1950, 1080, 870)   # 1,500+600-150 ; 1,200-120
    inc = acct.get("/api/reports/income-statement").json()
    assert inc["total_revenue"] == 15000 and inc["net_profit"] == 12000                 # 13,000 + 2,000 - rent 3,000
    tb = acct.get("/api/reports/trial-balance").json()
    assert tb["balanced"]


def test_10_manual_entry_on_control_account_is_flagged(erp):
    acct, approver = erp["acct"], erp["approver"]
    j = acct.post("/api/journals", json={"date": "2026-06-01", "description": "manual adjustment",
                                          "lines": [{"account_code": "1210", "debit": 100}, {"account_code": "4210", "credit": 100}]}).json()
    approver.post(f"/api/journals/{j['id']}/post")
    ag = acct.get("/api/reports/aging?kind=customer&as_of=2026-06-30").json()
    assert ag["control_balance"] == 2050 and ag["difference"] == 100 and not ag["reconciled"]


def test_11_history_and_viewer(erp):
    acct, viewer = erp["acct"], erp["viewer"]
    acts = [h["action"] for h in acct.get(f"/api/invoices/{ST['inv2']}/history").json()]
    assert acts == ["create", "update_draft", "post"]
    assert viewer.get("/api/invoices?side=purchase").status_code == 200
    assert viewer.post("/api/invoices", json={"doc_type": "sales", "party_id": ST["cust"], "date": "2026-03-01",
                                              "lines": [_ln("x", 1, 1, "4110")]}).status_code == 403
    nums = sorted((r["doc_type"], r["number"]) for r in acct.get("/api/invoices?side=sales").json())
    assert nums == [("sales", 1), ("sales", 2), ("sales_credit", 1)]                  # deleted drafts left no gaps


def test_12_allocations_are_rechecked_at_posting(erp):
    acct, approver = erp["acct"], erp["approver"]
    body = {"kind": "receipt", "party_id": ST["cust"], "date": "2026-07-01", "amount": 2600, "cash_account": "1110",
            "allocations": [{"invoice_id": ST["inv2"], "amount": 2600}]}
    a, b = (acct.post("/api/payments", json=body).json() for _ in range(2))       # both fit while neither is posted
    assert approver.post(f"/api/payments/{a['id']}/post").status_code == 200
    r = approver.post(f"/api/payments/{b['id']}/post")
    assert r.status_code == 400 and "outstanding" in r.json()["detail"]
    assert acct.get(f"/api/payments/{b['id']}").json()["status"] == "draft" and acct.get(f"/api/invoices/{ST['inv2']}").json()["outstanding"] == 0


def test_13_void_receipt_maker_checker(erp):
    acct, approver, admin = erp["acct"], erp["approver"], erp["admin"]
    rv = next(p for p in acct.get("/api/payments?kind=receipt").json() if p["number"] == 1)       # RV-000001: 15,000 on 20 April
    draft = next(p for p in acct.get("/api/payments?kind=receipt").json() if p["status"] == "draft")
    vr = f"/api/payments/{rv['id']}/void-request"
    assert acct.post(f"/api/payments/{draft['id']}/void-request", json={"date": "2026-08-01", "reason": "Entered twice"}).status_code == 400
    assert acct.post(vr, json={"date": "2026-08-01", "reason": "x"}).status_code == 400                # reason required
    assert acct.post(vr, json={"date": "2026-04-19", "reason": "Cheque returned unpaid"}).status_code == 400   # before the receipt
    assert approver.post(f"/api/payments/{rv['id']}/void").status_code == 400                          # nothing requested yet
    # a request can be withdrawn, and whoever requested a void never approves it
    assert approver.post(vr, json={"date": "2026-08-01", "reason": "Cheque returned unpaid"}).json()["void_requested"]
    assert approver.post(f"/api/payments/{rv['id']}/void").status_code == 403
    assert acct.delete(vr).json()["void_requested"] is False
    assert acct.post(vr, json={"date": "2026-08-01", "reason": "Cheque returned unpaid"}).status_code == 200
    assert acct.post(vr, json={"date": "2026-08-01", "reason": "Cheque returned unpaid"}).status_code == 400   # already requested
    assert acct.post(f"/api/payments/{rv['id']}/void").status_code == 403                               # accountant cannot post
    pm = approver.post(f"/api/payments/{rv['id']}/void").json()
    assert pm["voided"] and pm["voided_by"] == "approver" and pm["status"] == "posted"
    assert admin.post(f"/api/payments/{rv['id']}/void").status_code == 409
    assert acct.post(vr, json={"date": "2026-08-02", "reason": "Cheque returned unpaid"}).status_code == 400
    j, lines = _jlines(approver, pm["void_journal_id"])
    assert lines == [("1120", 0, 15000), ("1210", 15000, 0)] and j["date"] == "2026-08-01" and j["source"] == "receipt_void"
    assert (j["created_by"], j["posted_by"]) == ("acct", "approver") and j["document"]["is_void"] == 1
    assert approver.post(f"/api/journals/{j['id']}/reverse", json={"date": "2026-08-02"}).status_code == 400
    acts = [h["action"] for h in acct.get(f"/api/payments/{rv['id']}/history").json()]
    assert acts == ["create", "post", "void_request", "void_cancel", "void_request", "void"]

    # the invoices are open again: 12,350 on invoice 1 and 2,000 on invoice 2 (its other 2,600 receipt still stands)
    assert acct.get(f"/api/invoices/{ST['inv1']}").json()["outstanding"] == 12350
    assert acct.get(f"/api/invoices/{ST['inv2']}").json()["outstanding"] == 2000
    # balance 13,500 + 4,600 - 1,150 - 15,000 - 2,600 + 15,000 = 14,350 (the 650 advance went with the voided receipt)
    assert {p["id"]: p["balance"] for p in acct.get("/api/parties/customer").json()}[ST["cust"]] == 14350
    st = acct.get(f"/api/parties/customer/{ST['cust']}/statement?start=2026-01-01&end=2026-12-31").json()
    assert (st["lines"][-1]["type"], st["lines"][-1]["debit"], st["closing"]) == ("receipt_void", 15000, 14350)

    # before the void date the receipt still counts; after it both invoices are over 90 days past due
    before = acct.get("/api/reports/aging?kind=customer&as_of=2026-07-15").json()
    assert before["totals"]["total"] == -650 and before["totals"]["unallocated"] == -650
    after = acct.get("/api/reports/aging?kind=customer&as_of=2026-08-31").json()
    assert after["totals"]["d90_plus"] == 14350 and after["totals"]["unallocated"] == 0 and after["totals"]["total"] == 14350
    # control account 1210 also holds the 100 manual entry of test 10, so both dates show that same difference
    assert (before["control_balance"], before["difference"]) == (-550, 100)
    assert (after["control_balance"], after["difference"]) == (14450, 100)
    # a new receipt can be allocated to the reopened invoice
    again = acct.post("/api/payments", json={"kind": "receipt", "party_id": ST["cust"], "date": "2026-08-05", "amount": 12350,
                                             "cash_account": "1120", "allocations": [{"invoice_id": ST["inv1"], "amount": 12350}]})
    assert again.status_code == 200
    acct.delete(f"/api/payments/{again.json()['id']}")


def test_14_void_columns_are_added_to_an_existing_database(tmp_path):
    import sqlite3
    from erp_app import db
    c = sqlite3.connect(tmp_path / "old.db")
    c.execute("CREATE TABLE payments (id INTEGER PRIMARY KEY, kind TEXT, amount REAL)")
    db._add_columns(c)
    db._add_columns(c)                                  # running it twice changes nothing
    cols = {r[1] for r in c.execute("PRAGMA table_info(payments)")}
    assert {"void_date", "void_reason", "void_requested_by", "void_journal_id", "voided_by", "voided_at"} <= cols
    c.close()
