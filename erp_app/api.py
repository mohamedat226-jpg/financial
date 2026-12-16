"""FastAPI application for Masar ERP: users, company settings, chart of accounts, journal entries, sales and purchases, reports."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import closing, config, db, fixed_assets, ledger, security, setup, trade
from .security import current_user, require

STATIC = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def _lifespan(_app):
    db.init()
    pwd = security.ensure_bootstrap_admin()
    if pwd:
        print(f"\n*** Initial admin account created: username 'admin', password '{pwd}' - change it after first login ***\n")
    yield


app = FastAPI(title="Masar ERP", version="1.0.0", lifespan=_lifespan)


def _call(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except ledger.LedgerError as e:
        raise HTTPException(400, str(e)) from None


def _company() -> dict:
    return db.q1("SELECT * FROM company WHERE id=1")


def _period(start: date | None, end: date | None) -> tuple[date, date]:
    """Default report period: the company's financial year, else the current calendar year."""
    c = _company()
    if start is None:
        start = date.fromisoformat(c["fy_start"]) if c["fy_start"] else date(date.today().year, 1, 1)
    if end is None:
        end = date.fromisoformat(c["fy_end"]) if c["fy_end"] else date(date.today().year, 12, 31)
    return start, end


# ------------------------------------------------------------------------------------------- auth
class LoginIn(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(body: LoginIn):
    return {"token": security.login(body.username, body.password)}


@app.post("/api/logout")
def logout(user=Depends(current_user)):
    security.logout(user["token"])
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    u = {k: user[k] for k in ("id", "username", "full_name", "role")}
    return {**u, "permissions": {p: security.can(user, p) for p in security.PERMISSIONS}}


# ------------------------------------------------------------------------------------------ users
class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_.\-]+$")
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=200)
    role: str


class UserUpdate(BaseModel):
    role: str | None = None
    active: bool | None = None


@app.get("/api/users")
def users(user=Depends(require("manage_users"))):
    return db.q("SELECT id,username,full_name,role,active,created_at FROM users ORDER BY username")


@app.post("/api/users")
def create_user(body: UserIn, user=Depends(require("manage_users"))):
    try:
        uid = security.create_user(body.username, body.full_name, body.password, body.role, by=user["username"])
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return db.q1("SELECT id,username,full_name,role,active,created_at FROM users WHERE id=?", (uid,))


@app.put("/api/users/{uid}")
def update_user(uid: int, body: UserUpdate, user=Depends(require("manage_users"))):
    u = db.q1("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        raise HTTPException(404, "User not found")
    if uid == user["id"]:
        raise HTTPException(400, "You cannot change your own role or deactivate yourself")
    if body.role is not None and body.role not in security.ROLE_RANK:
        raise HTTPException(400, "Invalid role")
    with db.tx() as c:
        if body.role is not None and body.role != u["role"]:
            c.execute("UPDATE users SET role=? WHERE id=?", (body.role, uid))
            db.log(user["username"], "user", uid, "role", field="role", old=u["role"], new=body.role, c=c)
        if body.active is not None and int(body.active) != u["active"]:
            c.execute("UPDATE users SET active=? WHERE id=?", (int(body.active), uid))
            if not body.active:
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            db.log(user["username"], "user", uid, "active", field="active", old=bool(u["active"]), new=body.active, c=c)
    return db.q1("SELECT id,username,full_name,role,active,created_at FROM users WHERE id=?", (uid,))


# ---------------------------------------------------------------------------------------- company
class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    name_ar: str = Field(min_length=1, max_length=200)
    vat_number: str | None = None
    cr_number: str | None = None
    city: str | None = Field(default=None, max_length=80)
    fy_start: date
    fy_end: date


@app.get("/api/company")
def company(user=Depends(current_user)):
    return _company()


@app.put("/api/company")
def update_company(body: CompanyIn, user=Depends(require("settings"))):
    vat = (body.vat_number or "").strip() or None
    cr = (body.cr_number or "").strip() or None
    if vat and not re.fullmatch(r"3\d{13}3", vat):
        raise HTTPException(400, "VAT registration number must be 15 digits that start and end with 3")
    if cr and not re.fullmatch(r"\d{10}", cr):
        raise HTTPException(400, "Commercial registration number must be 10 digits")
    if body.fy_start >= body.fy_end:
        raise HTTPException(400, "The financial year must end after it starts")
    if (body.fy_end - body.fy_start).days > 548:
        raise HTTPException(400, "A financial year cannot be longer than 18 months")
    old = _company()
    new = {"name": body.name.strip(), "name_ar": body.name_ar.strip(), "vat_number": vat, "cr_number": cr,
           "city": (body.city or "").strip() or None, "fy_start": body.fy_start.isoformat(), "fy_end": body.fy_end.isoformat()}
    with db.tx() as c:
        c.execute("UPDATE company SET name=?, name_ar=?, vat_number=?, cr_number=?, city=?, fy_start=?, fy_end=?, updated_by=?, updated_at=? "
                  "WHERE id=1", (*new.values(), user["username"], db.now()))
        db.log(user["username"], "company", 1, "update", old={k: old[k] for k in new}, new=new, c=c)
    return _company()


# --------------------------------------------------------------------------------------- accounts
class AccountIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    name_ar: str = Field(min_length=1, max_length=120)
    type: str
    subtype: str | None = None


@app.get("/api/accounts")
def accounts(user=Depends(current_user)):
    return ledger.accounts()


@app.post("/api/accounts")
def add_account(body: AccountIn, user=Depends(require("edit"))):
    aid = _call(ledger.add_account, body.code, body.name, body.name_ar, body.type, body.subtype, user["username"])
    return db.q1("SELECT * FROM accounts WHERE id=?", (aid,))


@app.post("/api/accounts/standard")
def load_standard(user=Depends(require("edit"))):
    return {"added": ledger.load_standard_chart(user["username"])}


# --------------------------------------------------------------------------------------- journals
class LineIn(BaseModel):
    account_code: str
    description: str | None = Field(default=None, max_length=300)
    debit: float = 0
    credit: float = 0


class JournalIn(BaseModel):
    date: date
    description: str = Field(max_length=300)
    reference: str | None = Field(default=None, max_length=100)
    lines: list[LineIn] = Field(max_length=500)


class ExplanationIn(BaseModel):
    text: str = Field(max_length=4000)


class ReverseIn(BaseModel):
    date: date


def _journal(jid: int) -> dict:
    j = ledger.get_journal(jid)
    if not j:
        raise HTTPException(404, "Entry not found")
    return j


@app.get("/api/journals")
def journals(status: str | None = None, user=Depends(current_user)):
    return ledger.list_journals(status)


@app.post("/api/journals")
def create_journal(body: JournalIn, user=Depends(require("edit"))):
    jid = _call(ledger.create_journal, body.date, body.description, body.reference, [x.model_dump() for x in body.lines], user["username"])
    return ledger.get_journal(jid)


@app.get("/api/journals/{jid}")
def journal(jid: int, user=Depends(current_user)):
    return _journal(jid)


@app.put("/api/journals/{jid}")
def update_journal(jid: int, body: JournalIn, user=Depends(require("edit"))):
    if _journal(jid)["status"] != "draft":
        raise HTTPException(409, "A posted entry cannot be changed; create a reversing entry instead")
    _call(ledger.update_draft, jid, body.date, body.description, body.reference, [x.model_dump() for x in body.lines], user["username"])
    return ledger.get_journal(jid)


@app.post("/api/journals/{jid}/post")
def post_journal(jid: int, user=Depends(require("post"))):
    j = _journal(jid)
    if j["status"] != "draft":
        raise HTTPException(409, "Entry is already posted")
    if user["username"] in j["preparers"]:      # maker-checker: the preparer never posts their own entry
        raise HTTPException(403, ledger.SOD_MESSAGE)
    _call(ledger.post_journal, jid, user["username"])
    return ledger.get_journal(jid)


@app.post("/api/journals/{jid}/reverse")
def reverse_journal(jid: int, body: ReverseIn, user=Depends(require("edit"))):
    _journal(jid)
    rid = _call(ledger.reverse_journal, jid, body.date, user["username"])
    return ledger.get_journal(rid)


@app.put("/api/journals/{jid}/explanation")
def explanation(jid: int, body: ExplanationIn, user=Depends(require("edit"))):
    _journal(jid)
    ledger.set_explanation(jid, body.text, user["username"])
    return ledger.get_journal(jid)


@app.get("/api/journals/{jid}/history")
def history(jid: int, user=Depends(current_user)):
    _journal(jid)
    return db.q("SELECT ts,user,action,field,note FROM audit_log WHERE entity='journal' AND entity_id=? ORDER BY id", (jid,))


ATTACH = {".pdf": ("application/pdf", (b"%PDF-",)), ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
          ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)), ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",))}


def _safe_name(name: str) -> str:
    name = os.path.basename(name or "file")
    return re.sub(r"[^\w؀-ۿ .()\-]+", "_", name)[:180] or "file"


@app.post("/api/journals/{jid}/attachments")
def attach(jid: int, file: UploadFile = File(...), user=Depends(require("edit"))):
    _journal(jid)
    name = _safe_name(file.filename)
    ext = Path(name).suffix.lower()
    if ext not in ATTACH:
        raise HTTPException(400, f"{name}: only PDF, PNG and JPEG files can be attached")
    data = file.file.read(config.MAX_ATTACHMENT_BYTES + 1)
    if len(data) > config.MAX_ATTACHMENT_BYTES:
        raise HTTPException(413, f"{name}: exceeds the size limit")
    mime, magics = ATTACH[ext]
    if not data or not any(data.lstrip()[:16].startswith(m) for m in magics):
        raise HTTPException(400, f"{name}: the file content does not match its type")
    sha = hashlib.sha256(data).hexdigest()
    path = config.UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, stat.S_IRUSR | stat.S_IRGRP)   # originals are kept read-only
    with db.tx() as c:
        cur = c.execute("INSERT INTO attachments(journal_id,original_name,stored_path,sha256,size,mime,uploaded_by,uploaded_at) "
                        "VALUES (?,?,?,?,?,?,?,?)", (jid, name, str(path), sha, len(data), mime, user["username"], db.now()))
        db.log(user["username"], "journal", jid, "attach", note=f"{name} sha256={sha}", c=c)
    return {"id": cur.lastrowid, "name": name, "sha256": sha}


@app.get("/api/attachments/{aid}")
def attachment(aid: int, user=Depends(current_user)):
    a = db.q1("SELECT * FROM attachments WHERE id=?", (aid,))
    if not a:
        raise HTTPException(404, "Attachment not found")
    return FileResponse(a["stored_path"], media_type=a["mime"], filename=a["original_name"])



# ------------------------------------------------------------------------------- sales and purchases
class PartyIn(BaseModel):
    name: str = Field(max_length=200)
    name_ar: str = Field(max_length=200)
    vat_number: str | None = Field(default=None, max_length=20)
    cr_number: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=200)
    active: bool = True


class InvoiceLineIn(BaseModel):
    description: str = Field(max_length=300)
    quantity: float
    unit_price: float
    account_code: str
    vat_category: str = "S"


class InvoiceIn(BaseModel):
    doc_type: str
    party_id: int
    date: date
    due_date: date | None = None
    supplier_ref: str | None = Field(default=None, max_length=100)
    original_id: int | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[InvoiceLineIn] = Field(max_length=500)


class AllocationIn(BaseModel):
    invoice_id: int
    amount: float


class PaymentIn(BaseModel):
    kind: str
    party_id: int
    date: date
    amount: float
    cash_account: str
    reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)
    allocations: list[AllocationIn] = Field(default_factory=list, max_length=500)


def _kind(kind: str) -> str:
    if kind not in ("customer", "supplier"):
        raise HTTPException(404, "Unknown party kind")
    return kind


@app.get("/api/parties/{kind}")
def parties(kind: str, user=Depends(current_user)):
    return trade.parties(_kind(kind))


@app.post("/api/parties/{kind}")
def add_party(kind: str, body: PartyIn, user=Depends(require("edit"))):
    pid = _call(trade.add_party, _kind(kind), body.model_dump(), user["username"])
    return trade.party(pid)


@app.put("/api/parties/{kind}/{pid}")
def update_party(kind: str, pid: int, body: PartyIn, user=Depends(require("edit"))):
    p = trade.party(pid)
    if not p or p["kind"] != _kind(kind):
        raise HTTPException(404, "Not found")
    _call(trade.update_party, pid, body.model_dump(), user["username"])
    return trade.party(pid)


@app.get("/api/parties/{kind}/{pid}/statement")
def party_statement(kind: str, pid: int, start: date | None = None, end: date | None = None, user=Depends(current_user)):
    p = trade.party(pid)
    if not p or p["kind"] != _kind(kind):
        raise HTTPException(404, "Not found")
    return _call(trade.statement, pid, *_period(start, end))


def _invoice(iid: int) -> dict:
    inv = trade.get_invoice(iid)
    if not inv:
        raise HTTPException(404, "Document not found")
    return inv


@app.get("/api/invoices")
def invoices(side: str = "sales", status: str | None = None, party_id: int | None = None, user=Depends(current_user)):
    types = ("sales", "sales_credit") if side == "sales" else ("purchase", "purchase_credit")
    return trade.list_invoices(types, status, party_id)


@app.get("/api/invoices/open")
def open_invoices(party_id: int, user=Depends(current_user)):
    p = trade.party(party_id)
    if not p:
        raise HTTPException(404, "Not found")
    t = ("sales",) if p["kind"] == "customer" else ("purchase",)
    return [r for r in trade.list_invoices(t, "posted", party_id) if r["outstanding"] > 0]


@app.post("/api/invoices")
def create_invoice(body: InvoiceIn, user=Depends(require("edit"))):
    iid = _call(trade.create_invoice, body.doc_type, body.model_dump(exclude={"doc_type"}), user["username"])
    return trade.get_invoice(iid)


@app.get("/api/invoices/{iid}")
def invoice(iid: int, user=Depends(current_user)):
    return _invoice(iid)


@app.put("/api/invoices/{iid}")
def update_invoice(iid: int, body: InvoiceIn, user=Depends(require("edit"))):
    if _invoice(iid)["status"] != "draft":
        raise HTTPException(409, "A posted document cannot be changed; issue a credit note instead")
    _call(trade.update_invoice, iid, body.model_dump(exclude={"doc_type"}), user["username"])
    return trade.get_invoice(iid)


@app.delete("/api/invoices/{iid}")
def delete_invoice(iid: int, user=Depends(require("edit"))):
    if _invoice(iid)["status"] != "draft":
        raise HTTPException(409, "A posted document cannot be deleted")
    _call(trade.delete_draft_invoice, iid, user["username"])
    return {"ok": True}


@app.post("/api/invoices/{iid}/post")
def post_invoice(iid: int, user=Depends(require("post"))):
    inv = _invoice(iid)
    if inv["status"] != "draft":
        raise HTTPException(409, "The document is already posted")
    if user["username"] in inv["preparers"]:
        raise HTTPException(403, ledger.SOD_MESSAGE)
    _call(trade.post_invoice, iid, user["username"])
    return trade.get_invoice(iid)


@app.get("/api/invoices/{iid}/history")
def invoice_history(iid: int, user=Depends(current_user)):
    _invoice(iid)
    return db.q("SELECT ts,user,action,field,note FROM audit_log WHERE entity='invoice' AND entity_id=? ORDER BY id", (iid,))


def _payment(pid: int) -> dict:
    pm = trade.get_payment(pid)
    if not pm:
        raise HTTPException(404, "Document not found")
    return pm


@app.get("/api/payments")
def payments(kind: str | None = None, party_id: int | None = None, user=Depends(current_user)):
    return trade.list_payments(kind, party_id)


@app.post("/api/payments")
def create_payment(body: PaymentIn, user=Depends(require("edit"))):
    d = body.model_dump(exclude={"kind"})
    pid = _call(trade.create_payment, body.kind, d, user["username"])
    return trade.get_payment(pid)


@app.get("/api/payments/{pid}")
def payment(pid: int, user=Depends(current_user)):
    return _payment(pid)


@app.put("/api/payments/{pid}")
def update_payment(pid: int, body: PaymentIn, user=Depends(require("edit"))):
    if _payment(pid)["status"] != "draft":
        raise HTTPException(409, "A posted document cannot be changed")
    _call(trade.update_payment, pid, body.model_dump(exclude={"kind"}), user["username"])
    return trade.get_payment(pid)


@app.delete("/api/payments/{pid}")
def delete_payment(pid: int, user=Depends(require("edit"))):
    if _payment(pid)["status"] != "draft":
        raise HTTPException(409, "A posted document cannot be deleted")
    _call(trade.delete_draft_payment, pid, user["username"])
    return {"ok": True}


@app.post("/api/payments/{pid}/post")
def post_payment(pid: int, user=Depends(require("post"))):
    pm = _payment(pid)
    if pm["status"] != "draft":
        raise HTTPException(409, "The document is already posted")
    if user["username"] in pm["preparers"]:
        raise HTTPException(403, ledger.SOD_MESSAGE)
    _call(trade.post_payment, pid, user["username"])
    return trade.get_payment(pid)


class VoidIn(BaseModel):
    date: date
    reason: str = Field(max_length=1000)


@app.post("/api/payments/{pid}/void-request")
def request_void(pid: int, body: VoidIn, user=Depends(require("edit"))):
    _payment(pid)
    _call(trade.request_void, pid, body.date, body.reason, user["username"])
    return trade.get_payment(pid)


@app.delete("/api/payments/{pid}/void-request")
def cancel_void(pid: int, user=Depends(require("edit"))):
    _payment(pid)
    _call(trade.cancel_void_request, pid, user["username"])
    return trade.get_payment(pid)


@app.post("/api/payments/{pid}/void")
def approve_void(pid: int, user=Depends(require("post"))):
    pm = _payment(pid)
    if pm["voided"]:
        raise HTTPException(409, "This document is already voided")
    if pm["void_requested"] and user["username"] == pm["void_requested_by"]:   # maker-checker on the void too
        raise HTTPException(403, ledger.SOD_MESSAGE)
    _call(trade.approve_void, pid, user["username"])
    return trade.get_payment(pid)


@app.get("/api/payments/{pid}/history")
def payment_history(pid: int, user=Depends(current_user)):
    _payment(pid)
    return db.q("SELECT ts,user,action,field,note FROM audit_log WHERE entity='payment' AND entity_id=? ORDER BY id", (pid,))


# ---------------------------------------------------------------------------------------- reports
@app.get("/api/reports/dashboard")
def dashboard(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.dashboard, *_period(start, end))


@app.get("/api/reports/trial-balance")
def trial_balance(start: date | None = None, end: date | None = None, before_closing: bool = False, user=Depends(current_user)):
    return _call(ledger.trial_balance, *_period(start, end), before_closing)


@app.get("/api/reports/ledger")
def account_statement(account: str, start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.account_statement, account, *_period(start, end))


@app.get("/api/reports/income-statement")
def income_statement(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.income_statement, *_period(start, end))


@app.get("/api/reports/balance-sheet")
def balance_sheet(as_of: date | None = None, user=Depends(current_user)):
    c = _company()
    as_of = as_of or _period(None, None)[1]
    closed = closing.fy_containing(as_of)          # a date in a closed year shows that year's profit on its own line
    fy_start = date.fromisoformat(closed) if closed else date.fromisoformat(c["fy_start"]) if c["fy_start"] else None
    return ledger.balance_sheet(as_of, fy_start)


@app.get("/api/reports/vat")
def vat(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.vat_summary, *_period(start, end))


@app.get("/api/reports/aging")
def aging(kind: str = "customer", as_of: date | None = None, user=Depends(current_user)):
    return _call(trade.aging, kind, as_of or date.today())


# -------------------------------------------------------------------------------------- year-end closing
class CloseIn(BaseModel):
    fy_start: date
    fy_end: date
    equity_account: str


@app.get("/api/closing")
def closing_preview(fy_start: date | None = None, fy_end: date | None = None, equity_account: str | None = None,
                    user=Depends(current_user)):
    s, e = _period(fy_start, fy_end)
    return closing.preview(s, e, equity_account)


@app.get("/api/closing/history")
def closing_history(user=Depends(current_user)):
    return closing.history()


@app.post("/api/closing")
def closing_request(body: CloseIn, user=Depends(require("edit"))):
    cid = _call(closing.request, body.fy_start, body.fy_end, body.equity_account, user["username"])
    return db.q1("SELECT * FROM fiscal_closes WHERE id=?", (cid,))


@app.post("/api/closing/{cid}/approve")
def closing_approve(cid: int, user=Depends(require("post"))):
    f = db.q1("SELECT * FROM fiscal_closes WHERE id=?", (cid,))
    if not f:
        raise HTTPException(404, "Not found")
    if f["status"] == "requested" and f["requested_by"] == user["username"]:
        raise HTTPException(403, ledger.SOD_MESSAGE)
    _call(closing.approve, cid, user["username"])
    return db.q1("SELECT * FROM fiscal_closes WHERE id=?", (cid,))


@app.delete("/api/closing/{cid}")
def closing_cancel(cid: int, user=Depends(require("edit"))):
    _call(closing.cancel, cid, user["username"])
    return db.q1("SELECT * FROM fiscal_closes WHERE id=?", (cid,))


# -------------------------------------------------------------------------------------------- setup
class OpeningLineIn(BaseModel):
    account_code: str
    debit: float = 0
    credit: float = 0


class OpeningIn(BaseModel):
    date: date
    lines: list[OpeningLineIn]


class NoOpeningIn(BaseModel):
    none: bool


@app.get("/api/setup")
def setup_status(user=Depends(current_user)):
    return setup.status()


@app.get("/api/setup/opening")
def setup_opening(user=Depends(current_user)):
    oj = setup.opening_journal()
    return {"accounts": setup.opening_accounts(), "clearing_account": setup.clearing_account(),
            "journal": ledger.get_journal(oj["id"]) if oj else None, "default_date": setup.default_opening_date()}


@app.post("/api/setup/opening")
def setup_opening_create(body: OpeningIn, user=Depends(require("edit"))):
    jid = _call(setup.create_opening, body.date, [x.model_dump() for x in body.lines], user["username"])
    return ledger.get_journal(jid)


@app.put("/api/setup/opening/{jid}")
def setup_opening_update(jid: int, body: OpeningIn, user=Depends(require("edit"))):
    _call(setup.update_opening, jid, body.date, [x.model_dump() for x in body.lines], user["username"])
    return ledger.get_journal(jid)


@app.post("/api/setup/no-opening")
def setup_no_opening(body: NoOpeningIn, user=Depends(require("settings"))):
    _call(setup.mark_no_opening, body.none, user["username"])
    return setup.status()


# ------------------------------------------------------------------------------------------ fixed assets
class AssetIn(BaseModel):
    code: str = Field(max_length=40)
    name: str = Field(max_length=200)
    name_ar: str = Field(max_length=200)
    asset_account: str
    accum_account: str
    expense_account: str
    acquired_on: date
    in_service: date
    cost: float
    residual: float = 0
    life_months: int
    opening_dep: float = 0
    reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class DisposalIn(BaseModel):
    disposal_date: date
    disposal_proceeds: float = 0
    disposal_vat_category: str = "S"
    disposal_account: str | None = None
    gain_account: str
    loss_account: str
    disposal_reason: str = Field(max_length=500)


class RunIn(BaseModel):
    run_date: date


def _asset(aid: int) -> dict:
    a = fixed_assets.get_asset(aid)
    if not a:
        raise HTTPException(404, "Not found")
    return a


@app.get("/api/assets")
def assets(user=Depends(current_user)):
    return fixed_assets.list_assets()


@app.post("/api/assets")
def create_asset(body: AssetIn, user=Depends(require("edit"))):
    return _asset(_call(fixed_assets.create_asset, body.model_dump(), user["username"]))


@app.get("/api/assets/register")
def asset_register(as_of: date | None = None, user=Depends(current_user)):
    return fixed_assets.register(as_of or date.today())


@app.get("/api/assets/{aid}")
def asset(aid: int, user=Depends(current_user)):
    return _asset(aid)


@app.put("/api/assets/{aid}")
def update_asset(aid: int, body: AssetIn, user=Depends(require("edit"))):
    _asset(aid)
    _call(fixed_assets.update_asset, aid, body.model_dump(), user["username"])
    return _asset(aid)


@app.delete("/api/assets/{aid}")
def delete_asset(aid: int, user=Depends(require("edit"))):
    _asset(aid)
    _call(fixed_assets.delete_asset, aid, user["username"])
    return {"ok": True}


@app.post("/api/assets/{aid}/disposal/preview")
def disposal_preview(aid: int, body: DisposalIn, user=Depends(current_user)):
    _asset(aid)
    return _call(fixed_assets.disposal_preview, aid, body.model_dump())


@app.post("/api/assets/{aid}/disposal")
def request_disposal(aid: int, body: DisposalIn, user=Depends(require("edit"))):
    _asset(aid)
    _call(fixed_assets.request_disposal, aid, body.model_dump(), user["username"])
    return _asset(aid)


@app.post("/api/assets/{aid}/disposal/approve")
def approve_disposal(aid: int, user=Depends(require("post"))):
    a = _asset(aid)
    if a["disposal_pending"] and a["disposal_requested_by"] == user["username"]:
        raise HTTPException(403, ledger.SOD_MESSAGE)
    _call(fixed_assets.approve_disposal, aid, user["username"])
    return _asset(aid)


@app.delete("/api/assets/{aid}/disposal")
def cancel_disposal(aid: int, user=Depends(require("edit"))):
    _asset(aid)
    _call(fixed_assets.cancel_disposal, aid, user["username"])
    return _asset(aid)


@app.get("/api/depreciation")
def depreciation_preview(run_date: date | None = None, user=Depends(current_user)):
    return fixed_assets.run_preview(run_date or date.today())


@app.get("/api/depreciation/runs")
def depreciation_runs(user=Depends(current_user)):
    return fixed_assets.runs()


@app.post("/api/depreciation")
def depreciation_request(body: RunIn, user=Depends(require("edit"))):
    rid = _call(fixed_assets.request_run, body.run_date, user["username"])
    return db.q1("SELECT * FROM depreciation_runs WHERE id=?", (rid,))


@app.post("/api/depreciation/{rid}/approve")
def depreciation_approve(rid: int, user=Depends(require("post"))):
    r = db.q1("SELECT * FROM depreciation_runs WHERE id=?", (rid,))
    if not r:
        raise HTTPException(404, "Not found")
    if r["status"] == "requested" and r["requested_by"] == user["username"]:
        raise HTTPException(403, ledger.SOD_MESSAGE)
    _call(fixed_assets.approve_run, rid, user["username"])
    return db.q1("SELECT * FROM depreciation_runs WHERE id=?", (rid,))


@app.delete("/api/depreciation/{rid}")
def depreciation_cancel(rid: int, user=Depends(require("edit"))):
    _call(fixed_assets.cancel_run, rid, user["username"])
    return db.q1("SELECT * FROM depreciation_runs WHERE id=?", (rid,))


# ----------------------------------------------------------------------------------------- static
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"),
                        headers={"Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                                                            "object-src 'none'; frame-ancestors 'none'",
                                 "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
