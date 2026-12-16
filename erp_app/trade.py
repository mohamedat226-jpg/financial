"""Sales and purchases: customers, suppliers, invoices, credit notes, receipts, payments and the aging of balances.

Rules:
- Documents are saved as drafts. Posting is done by a different user (maker-checker), gives the document its sequential
  number (no gaps from deleted drafts) and writes its journal entry, posted, in the same transaction.
- A posted document never changes. A sales or purchase invoice is corrected with a credit note against it, which can
  never exceed what is still outstanding on the invoice.
- VAT per line: S = standard rate, Z = zero-rated (0 %), E = exempt (0 %, no VAT). Amounts are rounded per line to 2 dp.
- Receipts and payments are allocated to posted invoices of the same party; an allocation can never exceed what is
  outstanding. Any amount not allocated stays on the party's account as an advance.
- A posted receipt or payment entered in error is voided, never changed or deleted: one user requests the void (date and
  reason), a different user with the post permission approves it, and approval writes a posted entry that swaps the original
  debits and credits. From the void date its allocations no longer count, so the invoices are open again.
- Customer and supplier balances come from posted documents only. The aging report also shows the control account's
  ledger balance so a difference (for example a manual journal on the control account) is visible.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from . import db, ledger
from .ledger import TOL, LedgerError, r2

# Saudi standard VAT rate since 1 July 2020 (ZATCA). Change here if the rate changes; posted documents keep their own rate.
STANDARD_VAT_RATE = 0.15
VAT_CATEGORIES = {"S": STANDARD_VAT_RATE, "Z": 0.0, "E": 0.0}
DOC = {   # doc_type -> party kind, journal source, sign (+1 invoice, -1 credit note), prefix
    "sales": ("customer", "sales_invoice", 1, "SI"),
    "sales_credit": ("customer", "sales_credit", -1, "SC"),
    "purchase": ("supplier", "purchase_invoice", 1, "PI"),
    "purchase_credit": ("supplier", "purchase_credit", -1, "PC"),
}
PAY = {"receipt": ("customer", "RV"), "payment": ("supplier", "PV")}
CONTROL = {"customer": "receivable", "supplier": "payable"}


def _half_up(v: float) -> float:
    """Round to 2 dp, half away from zero, on the decimal value as written (Python's round() would give 14.99 for 14.9985)."""
    return float(Decimal(repr(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) + 0.0


def _control_account(subtype: str) -> str:
    a = db.q1("SELECT code FROM accounts WHERE subtype=? ORDER BY code LIMIT 1", (subtype,))
    if not a:
        raise LedgerError(f"No account has the '{subtype}' subtype. Load the standard chart or add one first")
    return a["code"]


def _sod(preparers: list[str], user: str) -> None:
    if user in preparers:
        raise LedgerError(ledger.SOD_MESSAGE)


def _preparers(entity: str, eid: int, created_by: str) -> list[str]:
    rows = db.q("SELECT DISTINCT user FROM audit_log WHERE entity=? AND entity_id=? AND action='update_draft'", (entity, eid))
    return sorted({created_by, *(r["user"] for r in rows)})


# ------------------------------------------------------------------------------------------ parties
def _clean_party(kind: str, d: dict) -> dict:
    if kind not in CONTROL:
        raise LedgerError("Party kind must be customer or supplier")
    out = {k: (str(d.get(k) or "").strip() or None) for k in ("name", "name_ar", "vat_number", "cr_number", "city", "address", "phone", "email")}
    if not out["name"] or not out["name_ar"]:
        raise LedgerError("English and Arabic names are required")
    if out["vat_number"] and not re.fullmatch(r"3\d{13}3", out["vat_number"]):
        raise LedgerError("VAT registration number must be 15 digits that start and end with 3")
    if out["cr_number"] and not re.fullmatch(r"\d{10}", out["cr_number"]):
        raise LedgerError("Commercial registration number must be 10 digits")
    if out["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", out["email"]):
        raise LedgerError("The email address is not valid")
    return out


def add_party(kind: str, d: dict, user: str) -> int:
    p = _clean_party(kind, d)
    with db.tx() as c:
        cur = c.execute("INSERT INTO parties(kind,name,name_ar,vat_number,cr_number,city,address,phone,email,created_by,created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (kind, *p.values(), user, db.now()))
        db.log(user, "party", cur.lastrowid, "create", new={"kind": kind, **p}, c=c)
        return cur.lastrowid


def update_party(pid: int, d: dict, user: str) -> None:
    old = party(pid)
    p = _clean_party(old["kind"], d)
    active = int(bool(d.get("active", old["active"])))
    with db.tx() as c:
        c.execute("UPDATE parties SET name=?,name_ar=?,vat_number=?,cr_number=?,city=?,address=?,phone=?,email=?,active=? WHERE id=?",
                  (*p.values(), active, pid))
        db.log(user, "party", pid, "update", old={k: old[k] for k in (*p, "active")}, new={**p, "active": active}, c=c)


def party(pid: int) -> dict | None:
    return db.q1("SELECT * FROM parties WHERE id=?", (pid,))


def parties(kind: str) -> list[dict]:
    rows = db.q("SELECT * FROM parties WHERE kind=? ORDER BY name_ar", (kind,))
    bal = balances(kind)
    for r in rows:
        r["balance"] = bal.get(r["id"], 0.0)
    return rows


# ----------------------------------------------------------------------------------------- invoices
def _clean_invoice(doc_type: str, d: dict) -> dict:
    if doc_type not in DOC:
        raise LedgerError("Unknown document type")
    kind, _source, _sign, _ = DOC[doc_type]
    p = party(int(d.get("party_id") or 0))
    if not p or p["kind"] != kind:
        raise LedgerError(f"Choose a {kind}")
    if not p["active"]:
        raise LedgerError(f"This {kind} is inactive")
    dt = d["date"] if isinstance(d["date"], date) else date.fromisoformat(str(d["date"]))
    due = d.get("due_date") or dt
    due = due if isinstance(due, date) else date.fromisoformat(str(due))
    if due < dt:
        raise LedgerError("The due date cannot be before the document date")
    ledger.check_open(dt)
    supplier_ref = (d.get("supplier_ref") or "").strip() or None
    if doc_type.startswith("purchase") and not supplier_ref:
        raise LedgerError("Enter the supplier's document number")
    original_id = d.get("original_id")
    if doc_type.endswith("_credit"):
        o = db.q1("SELECT * FROM invoices WHERE id=?", (int(original_id or 0),))
        if not o or o["doc_type"] != doc_type.replace("_credit", "") or o["status"] != "posted":
            raise LedgerError("A credit note must refer to a posted invoice of the same type")
        if o["party_id"] != p["id"]:
            raise LedgerError("A credit note must be for the same party as its invoice")
        if dt.isoformat() < o["date"]:
            raise LedgerError("A credit note cannot be dated before its invoice")
    else:
        original_id = None
    lines = d.get("lines") or []
    if not lines:
        raise LedgerError("A document needs at least one line")
    accts = {a["code"]: a for a in ledger.accounts()}
    blocked = {"cash", "receivable", "payable", "vat_input", "vat_output"}
    out = []
    for i, ln in enumerate(lines, start=1):
        desc = (ln.get("description") or "").strip()
        if not desc:
            raise LedgerError(f"Line {i}: enter a description")
        qty, price = float(ln.get("quantity") or 0), float(ln.get("unit_price") or 0)
        if qty <= 0 or price < 0:
            raise LedgerError(f"Line {i}: quantity must be above zero and the price cannot be negative")
        a = accts.get(str(ln.get("account_code") or ""))
        allowed = ("revenue",) if doc_type.startswith("sales") else ("expense", "asset")
        cat = ln.get("vat_category") or "S"
        if a and a["subtype"] == "opening":
            # an opening invoice: a customer's or supplier's balance brought forward from earlier books, against the
            # opening balance clearing account. Its VAT was accounted for in the earlier books, so it carries none here.
            if doc_type.endswith("_credit"):
                raise LedgerError(f"Line {i}: the opening balance account is used on invoices only, not on credit notes")
            if cat != "E":
                raise LedgerError(f"Line {i}: an opening balance line carries no VAT; use category E")
        elif not a or a["type"] not in allowed or a["subtype"] in blocked:
            raise LedgerError(f"Line {i}: choose a {'revenue' if doc_type.startswith('sales') else 'expense or asset'} account")
        if cat not in VAT_CATEGORIES:
            raise LedgerError(f"Line {i}: VAT category must be S, Z or E")
        net = _half_up(qty * price)
        rate = VAT_CATEGORIES[cat]
        out.append({"line_no": i, "description": desc[:300], "quantity": qty, "unit_price": price, "account_code": a["code"],
                    "vat_category": cat, "vat_rate": rate, "net": net, "vat": _half_up(net * rate)})
    subtotal, vat = r2(sum(x["net"] for x in out)), r2(sum(x["vat"] for x in out))
    if subtotal + vat <= 0:
        raise LedgerError("The document total must be above zero")
    return {"party_id": p["id"], "date": dt.isoformat(), "due_date": due.isoformat(), "supplier_ref": supplier_ref,
            "original_id": original_id, "notes": (d.get("notes") or "").strip() or None,
            "subtotal": subtotal, "vat": vat, "total": r2(subtotal + vat), "lines": out}


def _check_supplier_ref(doc_type: str, inv: dict, exclude_id: int | None = None) -> None:
    if inv["supplier_ref"] and db.q1("SELECT 1 FROM invoices WHERE doc_type=? AND party_id=? AND supplier_ref=? AND id<>?",
                                     (doc_type, inv["party_id"], inv["supplier_ref"], exclude_id or 0)):
        raise LedgerError(f"This supplier's document {inv['supplier_ref']} is already recorded")


def _write_lines(c, iid: int, lines: list[dict]) -> None:
    c.executemany("INSERT INTO invoice_lines(invoice_id,line_no,description,quantity,unit_price,account_code,vat_category,vat_rate,net,vat) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)",
                  [(iid, x["line_no"], x["description"], x["quantity"], x["unit_price"], x["account_code"], x["vat_category"],
                    x["vat_rate"], x["net"], x["vat"]) for x in lines])


def create_invoice(doc_type: str, d: dict, user: str) -> int:
    inv = _clean_invoice(doc_type, d)
    _check_supplier_ref(doc_type, inv)
    with db.tx() as c:
        cur = c.execute("INSERT INTO invoices(doc_type,party_id,date,due_date,supplier_ref,original_id,notes,status,subtotal,vat,total,created_by,created_at) "
                        "VALUES (?,?,?,?,?,?,?,'draft',?,?,?,?,?)",
                        (doc_type, inv["party_id"], inv["date"], inv["due_date"], inv["supplier_ref"], inv["original_id"], inv["notes"],
                         inv["subtotal"], inv["vat"], inv["total"], user, db.now()))
        iid = cur.lastrowid
        _write_lines(c, iid, inv["lines"])
        db.log(user, "invoice", iid, "create", new={"doc_type": doc_type, "total": inv["total"]}, c=c)
    return iid


def update_invoice(iid: int, d: dict, user: str) -> None:
    old = db.q1("SELECT * FROM invoices WHERE id=?", (iid,))
    if old["status"] != "draft":
        raise LedgerError("A posted document cannot be changed")
    inv = _clean_invoice(old["doc_type"], d)
    _check_supplier_ref(old["doc_type"], inv, iid)
    with db.tx() as c:
        c.execute("UPDATE invoices SET party_id=?,date=?,due_date=?,supplier_ref=?,original_id=?,notes=?,subtotal=?,vat=?,total=? WHERE id=?",
                  (inv["party_id"], inv["date"], inv["due_date"], inv["supplier_ref"], inv["original_id"], inv["notes"],
                   inv["subtotal"], inv["vat"], inv["total"], iid))
        c.execute("DELETE FROM invoice_lines WHERE invoice_id=?", (iid,))
        _write_lines(c, iid, inv["lines"])
        db.log(user, "invoice", iid, "update_draft", old={"total": old["total"]}, new={"total": inv["total"]}, c=c)


def delete_draft_invoice(iid: int, user: str) -> None:
    old = db.q1("SELECT * FROM invoices WHERE id=?", (iid,))
    if old["status"] != "draft":
        raise LedgerError("A posted document cannot be deleted")
    with db.tx() as c:
        c.execute("DELETE FROM invoice_lines WHERE invoice_id=?", (iid,))
        c.execute("DELETE FROM invoices WHERE id=?", (iid,))
        db.log(user, "invoice", iid, "delete_draft", old={"doc_type": old["doc_type"], "total": old["total"]}, c=c)


def _live(as_of: str | None) -> tuple[str, tuple]:
    """SQL condition (on alias p) for a receipt or payment that counts at as_of: posted by then and not yet voided."""
    if as_of:
        return "p.status='posted' AND p.date<=? AND (p.void_journal_id IS NULL OR p.void_date>?)", (as_of, as_of)
    return "p.status='posted' AND p.void_journal_id IS NULL", ()


def _settled(iid: int, as_of: str | None = None) -> float:
    """Posted allocations of payments that are not voided, and posted credit notes, against an invoice (optionally at a date)."""
    live, largs = _live(as_of)
    args = (as_of,) if as_of else ()
    paid = db.q1("SELECT COALESCE(SUM(a.amount),0) s FROM allocations a JOIN payments p ON p.id=a.payment_id "
                 f"WHERE a.invoice_id=? AND {live}", (iid, *largs))["s"]
    cond2 = "AND date<=?" if as_of else ""
    credited = db.q1(f"SELECT COALESCE(SUM(total),0) s FROM invoices WHERE original_id=? AND status='posted' {cond2}", (iid, *args))["s"]
    return r2(paid + credited)


def outstanding(iid: int, as_of: str | None = None) -> float:
    inv = db.q1("SELECT total, doc_type, status FROM invoices WHERE id=?", (iid,))
    if not inv or inv["status"] != "posted" or inv["doc_type"].endswith("_credit"):
        return 0.0
    return r2(inv["total"] - _settled(iid, as_of))


def get_invoice(iid: int) -> dict | None:
    inv = db.q1("SELECT i.*, p.name AS party_name, p.name_ar AS party_name_ar, p.vat_number AS party_vat FROM invoices i "
                "JOIN parties p ON p.id=i.party_id WHERE i.id=?", (iid,))
    if not inv:
        return None
    inv["lines"] = db.q("SELECT l.*, a.name AS account_name, a.name_ar AS account_name_ar FROM invoice_lines l "
                        "LEFT JOIN accounts a ON a.code=l.account_code WHERE invoice_id=? ORDER BY line_no", (iid,))
    inv["prefix"] = DOC[inv["doc_type"]][3]
    inv["preparers"] = _preparers("invoice", iid, inv["created_by"])
    inv["outstanding"] = outstanding(iid)
    inv["original"] = db.q1("SELECT id, number, doc_type, total FROM invoices WHERE id=?", (inv["original_id"],)) if inv["original_id"] else None
    inv["credit_notes"] = db.q("SELECT id, number, date, total, status FROM invoices WHERE original_id=? ORDER BY id", (iid,))
    inv["allocations"] = db.q("SELECT a.amount, p.id AS payment_id, p.kind, p.number, p.date, p.status, "
                              "(p.void_journal_id IS NOT NULL) AS voided FROM allocations a "
                              "JOIN payments p ON p.id=a.payment_id WHERE a.invoice_id=? ORDER BY p.date, p.id", (iid,))
    inv["journal_number"] = db.q1("SELECT number FROM journals WHERE id=?", (inv["journal_id"],))["number"] if inv["journal_id"] else None
    return inv


def list_invoices(doc_types: tuple[str, ...], status: str | None = None, party_id: int | None = None) -> list[dict]:
    sql = ("SELECT i.id,i.doc_type,i.number,i.date,i.due_date,i.supplier_ref,i.status,i.subtotal,i.vat,i.total,i.party_id,"
           "p.name AS party_name,p.name_ar AS party_name_ar FROM invoices i JOIN parties p ON p.id=i.party_id "
           f"WHERE i.doc_type IN ({','.join('?' * len(doc_types))})")
    args: list = list(doc_types)
    if status in ("draft", "posted"):
        sql += " AND i.status=?"
        args.append(status)
    if party_id:
        sql += " AND i.party_id=?"
        args.append(party_id)
    rows = db.q(sql + " ORDER BY i.date DESC, i.id DESC", args)
    for r in rows:
        r["prefix"] = DOC[r["doc_type"]][3]
        r["outstanding"] = outstanding(r["id"])
    return rows


def post_invoice(iid: int, user: str) -> None:
    inv = get_invoice(iid)
    if inv["status"] != "draft":
        raise LedgerError("The document is already posted")
    _sod(inv["preparers"], user)
    doc_type = inv["doc_type"]
    kind, source, sign, prefix = DOC[doc_type]
    control = _control_account(CONTROL[kind])
    vat_acct = _control_account("vat_output" if doc_type.startswith("sales") else "vat_input") if inv["vat"] else None
    by_acct: dict[str, float] = defaultdict(float)
    for ln in inv["lines"]:
        by_acct[ln["account_code"]] += ln["net"]
    # sales: Dr receivable / Cr revenue, Cr VAT output. purchases: Dr expense or asset, Dr VAT input / Cr payable.
    # a credit note swaps the sides.
    is_sales = doc_type.startswith("sales")
    party_name = inv["party_name_ar"] or inv["party_name"]
    raw = [(control, inv["total"], is_sales)]
    raw += [(code, amt, not is_sales) for code, amt in sorted(by_acct.items())]
    if vat_acct:
        raw.append((vat_acct, inv["vat"], not is_sales))
    lines = []
    for code, amt, debit_side in raw:
        if sign < 0:
            debit_side = not debit_side
        lines.append({"account_code": code, "description": party_name, "debit": amt if debit_side else 0, "credit": 0 if debit_side else amt})
    clean = ledger._clean_lines(lines)
    with db.tx() as c:   # the write lock is held, so the outstanding check and the posting cannot interleave with another posting
        if inv["original_id"] and inv["total"] - outstanding(inv["original_id"]) > TOL:
            raise LedgerError(f"The credit note ({inv['total']:,.2f}) is more than the invoice's outstanding amount "
                              f"({outstanding(inv['original_id']):,.2f})")
        num = c.execute("SELECT COALESCE(MAX(number),0)+1 FROM invoices WHERE doc_type=?", (doc_type,)).fetchone()[0]
        ref = f"{prefix}-{num:06d}"
        desc = f"{ref} {party_name}" + (f" ({inv['supplier_ref']})" if inv["supplier_ref"] else "")
        jid = ledger.insert_posted_journal(c, date.fromisoformat(inv["date"]), desc, ref, clean, source, inv["created_by"], user)
        c.execute("UPDATE invoices SET status='posted', number=?, journal_id=?, posted_by=?, posted_at=? WHERE id=? AND status='draft'",
                  (num, jid, user, db.now(), iid))
        db.log(user, "invoice", iid, "post", field="status", old="draft", new="posted", note=f"{ref} journal {jid}", c=c)


# ----------------------------------------------------------------------------------- receipts / payments
def _clean_payment(kind: str, d: dict, exclude_id: int | None = None) -> dict:
    if kind not in PAY:
        raise LedgerError("Unknown payment type")
    pkind = PAY[kind][0]
    p = party(int(d.get("party_id") or 0))
    if not p or p["kind"] != pkind:
        raise LedgerError(f"Choose a {pkind}")
    dt = d["date"] if isinstance(d["date"], date) else date.fromisoformat(str(d["date"]))
    ledger.check_open(dt)
    amount = r2(float(d.get("amount") or 0))
    if amount <= 0:
        raise LedgerError("The amount must be above zero")
    cash = ledger.account(str(d.get("cash_account") or ""))
    if not cash or cash["subtype"] != "cash":
        raise LedgerError("Choose a cash or bank account")
    allocs = []
    want_type = "sales" if kind == "receipt" else "purchase"
    for a in d.get("allocations") or []:
        amt = r2(float(a.get("amount") or 0))
        if amt == 0:
            continue
        inv = db.q1("SELECT * FROM invoices WHERE id=?", (int(a.get("invoice_id") or 0),))
        if amt < 0 or not inv or inv["doc_type"] != want_type or inv["party_id"] != p["id"] or inv["status"] != "posted":
            raise LedgerError("Allocations must be positive and go to posted invoices of the same party")
        if inv["date"] > dt.isoformat():
            raise LedgerError("A receipt or payment cannot be allocated to an invoice dated after it")
        if amt - outstanding(inv["id"]) > TOL:
            raise LedgerError(f"Allocation {amt:,.2f} is more than the outstanding {outstanding(inv['id']):,.2f} on invoice "
                              f"{DOC[inv['doc_type']][3]}-{inv['number']:06d}")
        allocs.append({"invoice_id": inv["id"], "amount": amt})
    if len({a["invoice_id"] for a in allocs}) != len(allocs):
        raise LedgerError("Each invoice can appear only once in the allocations")
    if sum(a["amount"] for a in allocs) - amount > TOL:
        raise LedgerError("The allocations are more than the amount")
    return {"party_id": p["id"], "date": dt.isoformat(), "amount": amount, "cash_account": cash["code"],
            "reference": (d.get("reference") or "").strip() or None, "notes": (d.get("notes") or "").strip() or None, "allocations": allocs}


def create_payment(kind: str, d: dict, user: str) -> int:
    pm = _clean_payment(kind, d)
    with db.tx() as c:
        cur = c.execute("INSERT INTO payments(kind,party_id,date,amount,cash_account,reference,notes,status,created_by,created_at) "
                        "VALUES (?,?,?,?,?,?,?,'draft',?,?)",
                        (kind, pm["party_id"], pm["date"], pm["amount"], pm["cash_account"], pm["reference"], pm["notes"], user, db.now()))
        pid = cur.lastrowid
        c.executemany("INSERT INTO allocations(payment_id,invoice_id,amount) VALUES (?,?,?)",
                      [(pid, a["invoice_id"], a["amount"]) for a in pm["allocations"]])
        db.log(user, "payment", pid, "create", new={"kind": kind, "amount": pm["amount"], "allocations": pm["allocations"]}, c=c)
    return pid


def update_payment(pid: int, d: dict, user: str) -> None:
    old = db.q1("SELECT * FROM payments WHERE id=?", (pid,))
    if old["status"] != "draft":
        raise LedgerError("A posted document cannot be changed")
    pm = _clean_payment(old["kind"], d)
    with db.tx() as c:
        c.execute("UPDATE payments SET party_id=?,date=?,amount=?,cash_account=?,reference=?,notes=? WHERE id=?",
                  (pm["party_id"], pm["date"], pm["amount"], pm["cash_account"], pm["reference"], pm["notes"], pid))
        c.execute("DELETE FROM allocations WHERE payment_id=?", (pid,))
        c.executemany("INSERT INTO allocations(payment_id,invoice_id,amount) VALUES (?,?,?)",
                      [(pid, a["invoice_id"], a["amount"]) for a in pm["allocations"]])
        db.log(user, "payment", pid, "update_draft", old={"amount": old["amount"]}, new={"amount": pm["amount"], "allocations": pm["allocations"]}, c=c)


def delete_draft_payment(pid: int, user: str) -> None:
    old = db.q1("SELECT * FROM payments WHERE id=?", (pid,))
    if old["status"] != "draft":
        raise LedgerError("A posted document cannot be deleted")
    with db.tx() as c:
        c.execute("DELETE FROM allocations WHERE payment_id=?", (pid,))
        c.execute("DELETE FROM payments WHERE id=?", (pid,))
        db.log(user, "payment", pid, "delete_draft", old={"kind": old["kind"], "amount": old["amount"]}, c=c)


def get_payment(pid: int) -> dict | None:
    pm = db.q1("SELECT pm.*, p.name AS party_name, p.name_ar AS party_name_ar, a.name AS cash_name, a.name_ar AS cash_name_ar "
               "FROM payments pm JOIN parties p ON p.id=pm.party_id LEFT JOIN accounts a ON a.code=pm.cash_account WHERE pm.id=?", (pid,))
    if not pm:
        return None
    pm["prefix"] = PAY[pm["kind"]][1]
    pm["preparers"] = _preparers("payment", pid, pm["created_by"])
    pm["allocations"] = db.q("SELECT al.invoice_id, al.amount, i.doc_type, i.number, i.date, i.total FROM allocations al "
                             "JOIN invoices i ON i.id=al.invoice_id WHERE al.payment_id=? ORDER BY i.date, i.id", (pid,))
    for a in pm["allocations"]:
        a["prefix"] = DOC[a["doc_type"]][3]
    pm["unallocated"] = r2(pm["amount"] - sum(a["amount"] for a in pm["allocations"]))
    pm["journal_number"] = db.q1("SELECT number FROM journals WHERE id=?", (pm["journal_id"],))["number"] if pm["journal_id"] else None
    pm["voided"] = pm["void_journal_id"] is not None
    pm["void_requested"] = pm["void_requested_by"] is not None and not pm["voided"]
    pm["void_journal_number"] = (db.q1("SELECT number FROM journals WHERE id=?", (pm["void_journal_id"],))["number"]
                                 if pm["voided"] else None)
    return pm


def list_payments(kind: str | None = None, party_id: int | None = None) -> list[dict]:
    sql = ("SELECT pm.id,pm.kind,pm.number,pm.date,pm.amount,pm.reference,pm.status,pm.party_id,p.name AS party_name,"
           "(pm.void_journal_id IS NOT NULL) AS voided,(pm.void_requested_by IS NOT NULL AND pm.void_journal_id IS NULL) AS void_requested,"
           "p.name_ar AS party_name_ar FROM payments pm JOIN parties p ON p.id=pm.party_id WHERE 1=1")
    args: list = []
    if kind in PAY:
        sql += " AND pm.kind=?"
        args.append(kind)
    if party_id:
        sql += " AND pm.party_id=?"
        args.append(party_id)
    rows = db.q(sql + " ORDER BY pm.date DESC, pm.id DESC", args)
    for r in rows:
        r["prefix"] = PAY[r["kind"]][1]
    return rows


def post_payment(pid: int, user: str) -> None:
    pm = get_payment(pid)
    if pm["status"] != "draft":
        raise LedgerError("The document is already posted")
    _sod(pm["preparers"], user)
    pkind, prefix = PAY[pm["kind"]]
    control = _control_account(CONTROL[pkind])
    name = pm["party_name_ar"] or pm["party_name"]
    if pm["kind"] == "receipt":    # Dr cash / Cr receivable
        lines = [{"account_code": pm["cash_account"], "description": name, "debit": pm["amount"], "credit": 0},
                 {"account_code": control, "description": name, "debit": 0, "credit": pm["amount"]}]
    else:                          # Dr payable / Cr cash
        lines = [{"account_code": control, "description": name, "debit": pm["amount"], "credit": 0},
                 {"account_code": pm["cash_account"], "description": name, "debit": 0, "credit": pm["amount"]}]
    clean = ledger._clean_lines(lines)
    with db.tx() as c:
        # re-check every allocation against what is outstanding now (other documents may have been posted meanwhile)
        for a in pm["allocations"]:
            if a["amount"] - outstanding(a["invoice_id"]) > TOL:
                raise LedgerError(f"Allocation {a['amount']:,.2f} is more than the outstanding {outstanding(a['invoice_id']):,.2f} "
                                  f"on invoice {a['prefix']}-{a['number']:06d}")
        num = c.execute("SELECT COALESCE(MAX(number),0)+1 FROM payments WHERE kind=?", (pm["kind"],)).fetchone()[0]
        ref = f"{prefix}-{num:06d}"
        jid = ledger.insert_posted_journal(c, date.fromisoformat(pm["date"]), f"{ref} {name}", pm["reference"] or ref, clean,
                                           pm["kind"], pm["created_by"], user)
        c.execute("UPDATE payments SET status='posted', number=?, journal_id=?, posted_by=?, posted_at=? WHERE id=? AND status='draft'",
                  (num, jid, user, db.now(), pid))
        db.log(user, "payment", pid, "post", field="status", old="draft", new="posted", note=f"{ref} journal {jid}", c=c)


def request_void(pid: int, d: date, reason: str, user: str) -> None:
    pm = get_payment(pid)
    reason = (reason or "").strip()
    if pm["status"] != "posted":
        raise LedgerError("Only a posted receipt or payment is voided; a draft is simply deleted")
    if pm["voided"]:
        raise LedgerError("This document is already voided")
    if pm["void_requested"]:
        raise LedgerError("A void has already been requested for this document")
    if len(reason) < 5:
        raise LedgerError("Give the reason for the void")
    if d.isoformat() < pm["date"]:
        raise LedgerError("The void date cannot be before the document date")
    ledger.check_open(d)
    with db.tx() as c:
        c.execute("UPDATE payments SET void_date=?, void_reason=?, void_requested_by=?, void_requested_at=? WHERE id=? "
                  "AND void_requested_by IS NULL", (d.isoformat(), reason[:1000], user, db.now(), pid))
        db.log(user, "payment", pid, "void_request", new={"date": d.isoformat(), "reason": reason[:1000]}, c=c)


def cancel_void_request(pid: int, user: str) -> None:
    pm = get_payment(pid)
    if not pm["void_requested"]:
        raise LedgerError("There is no open void request on this document")
    with db.tx() as c:
        c.execute("UPDATE payments SET void_date=NULL, void_reason=NULL, void_requested_by=NULL, void_requested_at=NULL "
                  "WHERE id=? AND void_journal_id IS NULL", (pid,))
        db.log(user, "payment", pid, "void_cancel", old={"date": pm["void_date"], "reason": pm["void_reason"],
                                                         "requested_by": pm["void_requested_by"]}, c=c)


def approve_void(pid: int, user: str) -> None:
    """Write the voiding entry (the original lines with debits and credits swapped), posted, dated the void date."""
    pm = get_payment(pid)
    if not pm["void_requested"]:
        raise LedgerError("There is no open void request on this document")
    if user == pm["void_requested_by"]:
        raise LedgerError(ledger.SOD_MESSAGE)
    lines = db.q("SELECT account_code, description, debit, credit FROM journal_lines WHERE journal_id=? ORDER BY line_no", (pm["journal_id"],))
    clean = ledger._clean_lines([{"account_code": x["account_code"], "description": x["description"],
                                  "debit": x["credit"], "credit": x["debit"]} for x in lines])
    ref = f"{pm['prefix']}-{pm['number']:06d}"
    with db.tx() as c:
        jid = ledger.insert_posted_journal(c, date.fromisoformat(pm["void_date"]),
                                           f"إلغاء {ref} / Void of {ref}: {pm['void_reason']}", ref, clean,
                                           pm["kind"] + "_void", pm["void_requested_by"], user)
        cur = c.execute("UPDATE payments SET void_journal_id=?, voided_by=?, voided_at=? WHERE id=? AND void_journal_id IS NULL",
                        (jid, user, db.now(), pid))
        if cur.rowcount != 1:
            raise LedgerError("This document is already voided")
        db.log(user, "payment", pid, "void", note=f"{ref} void journal {jid}", c=c)


# -------------------------------------------------------------------------------- balances and aging
def balances(kind: str, as_of: str | None = None) -> dict[int, float]:
    """Balance per party from posted documents: invoices less credit notes less receipts/payments (positive = owed)."""
    cond = "AND date<=?" if as_of else ""
    args = (as_of,) if as_of else ()
    inv_t, cr_t = ("sales", "sales_credit") if kind == "customer" else ("purchase", "purchase_credit")
    pay_k = "receipt" if kind == "customer" else "payment"
    bal: dict[int, float] = defaultdict(float)
    for r in db.q(f"SELECT party_id, doc_type, SUM(total) s FROM invoices WHERE status='posted' AND doc_type IN (?,?) {cond} GROUP BY party_id, doc_type",
                  (inv_t, cr_t, *args)):
        bal[r["party_id"]] += r["s"] if r["doc_type"] == inv_t else -r["s"]
    for r in db.q(f"SELECT party_id, SUM(amount) s FROM payments WHERE status='posted' AND kind=? {cond} GROUP BY party_id", (pay_k, *args)):
        bal[r["party_id"]] -= r["s"]
    vcond = "AND void_date<=?" if as_of else ""
    for r in db.q(f"SELECT party_id, SUM(amount) s FROM payments WHERE void_journal_id IS NOT NULL AND kind=? {vcond} GROUP BY party_id",
                  (pay_k, *args)):
        bal[r["party_id"]] += r["s"]
    return {k: r2(v) for k, v in bal.items()}


def statement(pid: int, start: date, end: date) -> dict:
    """Party statement: opening balance, each posted document in the period with the running balance (positive = owed)."""
    p = party(pid)
    if not p:
        raise LedgerError("Party not found")
    if start > end:
        raise LedgerError("The start date is after the end date")
    s, e = start.isoformat(), end.isoformat()
    inv_t = "sales" if p["kind"] == "customer" else "purchase"
    docs = [{"date": r["date"], "kind": "invoice", "id": r["id"], "ref": f"{DOC[r['doc_type']][3]}-{r['number']:06d}",
             "type": r["doc_type"], "debit": r["total"] if r["doc_type"] == inv_t else 0.0,
             "credit": 0.0 if r["doc_type"] == inv_t else r["total"], "sort": (r["date"], 0, r["id"])}
            for r in db.q("SELECT * FROM invoices WHERE party_id=? AND status='posted' AND date<=?", (pid, e))]
    docs += [{"date": r["date"], "kind": "payment", "id": r["id"], "ref": f"{PAY[r['kind']][1]}-{r['number']:06d}", "type": r["kind"],
              "debit": 0.0, "credit": r["amount"], "sort": (r["date"], 1, r["id"])}
             for r in db.q("SELECT * FROM payments WHERE party_id=? AND status='posted' AND date<=?", (pid, e))]
    docs += [{"date": r["void_date"], "kind": "payment", "id": r["id"], "ref": f"{PAY[r['kind']][1]}-{r['number']:06d}",
              "type": r["kind"] + "_void", "debit": r["amount"], "credit": 0.0, "sort": (r["void_date"], 2, r["id"])}
             for r in db.q("SELECT * FROM payments WHERE party_id=? AND void_journal_id IS NOT NULL AND void_date<=?", (pid, e))]
    docs.sort(key=lambda x: x["sort"])
    opening = r2(sum(x["debit"] - x["credit"] for x in docs if x["date"] < s))
    bal, out = opening, []
    for x in docs:
        if x["date"] < s:
            continue
        bal += x["debit"] - x["credit"]
        out.append({k: x[k] for k in ("date", "kind", "id", "ref", "type", "debit", "credit")} | {"balance": r2(bal)})
    return {"party": p, "from": s, "to": e, "opening": opening, "lines": out, "closing": r2(bal)}


BUCKETS = ("current", "d1_30", "d31_60", "d61_90", "d90_plus")


def aging(kind: str, as_of: date) -> dict:
    """Outstanding posted invoices at as_of by days past the due date, per party; unallocated payments are shown apart."""
    if kind not in CONTROL:
        raise LedgerError("Aging is for customers or suppliers")
    e = as_of.isoformat()
    inv_t = "sales" if kind == "customer" else "purchase"
    rows: dict[int, dict] = {}
    for inv in db.q("SELECT i.id, i.party_id, i.due_date, i.total FROM invoices i WHERE i.doc_type=? AND i.status='posted' AND i.date<=?", (inv_t, e)):
        left = r2(inv["total"] - _settled(inv["id"], e))
        if abs(left) < TOL:
            continue
        days = (as_of - date.fromisoformat(inv["due_date"])).days
        b = "current" if days <= 0 else "d1_30" if days <= 30 else "d31_60" if days <= 60 else "d61_90" if days <= 90 else "d90_plus"
        r = rows.setdefault(inv["party_id"], {**{k: 0.0 for k in BUCKETS}, "unallocated": 0.0})
        r[b] += left
    pay_k = "receipt" if kind == "customer" else "payment"
    live, largs = _live(e)
    for pm in db.q("SELECT p.id, p.party_id, p.amount, (SELECT COALESCE(SUM(amount),0) FROM allocations WHERE payment_id=p.id) AS alloc "
                   f"FROM payments p WHERE p.kind=? AND {live}", (pay_k, *largs)):
        free = r2(pm["amount"] - pm["alloc"])
        if free >= TOL:
            r = rows.setdefault(pm["party_id"], {**{k: 0.0 for k in BUCKETS}, "unallocated": 0.0})
            r["unallocated"] -= free
    # credit notes beyond what they offset are impossible (capped at posting), so the buckets plus unallocated equal the balance
    out = []
    for pid, r in rows.items():
        p = party(pid)
        total = r2(sum(r[k] for k in BUCKETS) + r["unallocated"])
        out.append({"party_id": pid, "name": p["name"], "name_ar": p["name_ar"], **{k: r2(v) for k, v in r.items()}, "total": total})
    out.sort(key=lambda x: -x["total"])
    totals = {k: r2(sum(x[k] for x in out)) for k in (*BUCKETS, "unallocated", "total")}
    # the control account's ledger balance, for reconciliation with the subledger
    ctrl = db.q("SELECT code FROM accounts WHERE subtype=?", (CONTROL[kind],))
    gl = 0.0
    for a in ctrl:
        x = db.q1("SELECT COALESCE(SUM(l.debit-l.credit),0) s FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
                  "WHERE j.status='posted' AND l.account_code=? AND j.date<=?", (a["code"], e))["s"]
        gl += x
    gl = r2(gl if kind == "customer" else -gl)
    return {"kind": kind, "as_of": e, "rows": out, "totals": totals, "control_balance": gl,
            "difference": r2(gl - totals["total"]), "reconciled": abs(gl - totals["total"]) < TOL}
