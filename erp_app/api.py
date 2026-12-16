"""FastAPI application for Masar ERP: users, company settings, chart of accounts, journal entries and reports."""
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

from . import config, db, ledger, security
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


# ---------------------------------------------------------------------------------------- reports
@app.get("/api/reports/dashboard")
def dashboard(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.dashboard, *_period(start, end))


@app.get("/api/reports/trial-balance")
def trial_balance(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.trial_balance, *_period(start, end))


@app.get("/api/reports/ledger")
def account_statement(account: str, start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.account_statement, account, *_period(start, end))


@app.get("/api/reports/income-statement")
def income_statement(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.income_statement, *_period(start, end))


@app.get("/api/reports/balance-sheet")
def balance_sheet(as_of: date | None = None, user=Depends(current_user)):
    c = _company()
    fy_start = date.fromisoformat(c["fy_start"]) if c["fy_start"] else None
    return ledger.balance_sheet(as_of or _period(None, None)[1], fy_start)


@app.get("/api/reports/vat")
def vat(start: date | None = None, end: date | None = None, user=Depends(current_user)):
    return _call(ledger.vat_summary, *_period(start, end))


# ----------------------------------------------------------------------------------------- static
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"),
                        headers={"Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                                                            "object-src 'none'; frame-ancestors 'none'",
                                 "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
