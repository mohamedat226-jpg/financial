"""FastAPI application: client onboarding, bookkeeping workload assessment, automated pricing and quotations."""
from __future__ import annotations

import hashlib
import io
import os
import re
import sqlite3
import stat
import uuid
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import catalog as cat, config, db, labels, pricing, questionnaire as qn, reports, security, service, workload
from .errors import AppError, not_found
from .security import client_for, current_user, require

STATIC = config.BASE_DIR / "static"


@asynccontextmanager
async def _lifespan(_app):
    db.init()
    pwd = security.ensure_bootstrap_admin()
    if pwd:
        print(f"\n*** Initial admin account created: username 'admin', password '{pwd}' - change it after first login ***\n", flush=True)
    yield


app = FastAPI(title="Al Masar – Client Onboarding & Pricing", version="1.0.0", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(AppError)
async def _app_error(_r: Request, e: AppError):
    return JSONResponse(e.body(), e.status)


@app.exception_handler(sqlite3.IntegrityError)
async def _dup(_r: Request, _e: sqlite3.IntegrityError):
    return JSONResponse(AppError(409, "This record conflicts with an existing one", "يتعارض السجل مع سجل قائم").body(), 409)


@app.exception_handler(RequestValidationError)
async def _invalid(_r: Request, e: RequestValidationError):
    f = str(next((x for x in reversed(e.errors()[0]["loc"][1:]) if isinstance(x, str)), ""))
    return JSONResponse(AppError(422, f"Invalid value: {labels.field(f, 0)}", f"قيمة غير صحيحة: {labels.field(f, 1)}").body(), 422)


@app.middleware("http")
async def _headers(request: Request, call_next):
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    if request.url.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/healthz", include_in_schema=False)
def healthz():
    db.q1("SELECT 1 FROM users LIMIT 1")
    return {"ok": True}


# ------------------------------------------------------------------------------------------- auth
class LoginIn(BaseModel):
    username: str = Field(max_length=60)
    password: str = Field(max_length=200)


class PasswordIn(BaseModel):
    old: str = Field(max_length=200)
    new: str = Field(max_length=200)


@app.post("/api/login")
def login(b: LoginIn):
    return {"token": security.login(b.username, b.password)}


@app.post("/api/logout")
def logout(user=Depends(current_user)):
    security.logout(user["token_hash"])
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return {k: user[k] for k in ("id", "username", "full_name", "role")} | {"permissions": sorted(user["perms"])}


class NameIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)


@app.put("/api/me")
def change_name(b: NameIn, user=Depends(current_user)):
    name = b.full_name.strip()
    if not name:
        raise AppError(422, "Name is required", "الاسم مطلوب")
    if name != user["full_name"]:
        with db.tx() as c:
            c.execute("UPDATE users SET full_name=? WHERE id=?", (name, user["id"]))
            db.log(user["username"], "user", user["id"], "name", field="full_name", old=user["full_name"], new=name)
    return {"ok": True}


@app.post("/api/me/password")
def change_password(b: PasswordIn, user=Depends(current_user)):
    u = db.q1("SELECT password_hash FROM users WHERE id=?", (user["id"],))
    if not security.verify_password(b.old, u["password_hash"]):
        raise AppError(400, "Current password is incorrect", "كلمة المرور الحالية غير صحيحة")
    security.check_password(b.new)
    with db.tx() as c:
        c.execute("UPDATE users SET password_hash=? WHERE id=?", (security.hash_password(b.new), user["id"]))
        c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (user["id"], user["token_hash"]))
        db.log(user["username"], "user", user["id"], "password")
    return {"ok": True}


@app.get("/api/meta")
def meta(user=Depends(current_user)):
    lab = lambda d: {k: {"en": v[0], "ar": v[1]} for k, v in d.items()}
    return {"sections": lab(qn.SECTIONS), "questions": qn.QUESTIONS, "legal_types": lab(cat.LEGAL_TYPES), "statuses": lab(cat.STATUSES),
            "moves": cat.MANUAL_MOVES, "frequencies": lab(cat.FREQ_LABELS), "responsibility": lab(cat.RESPONSIBILITY), "levels": lab(cat.LEVELS),
            "drivers": lab(cat.DRIVERS), "doc_types": lab(cat.DOC_TYPES), "price_sections": lab(pricing.SECTIONS), "buckets": lab(cat.BUCKETS), "metrics": lab(cat.METRICS),
            "services": db.q("SELECT code,name_en,name_ar,category,default_frequency FROM services ORDER BY sort"),
            "activities": db.q("SELECT * FROM business_activities ORDER BY id"),
            "staff": db.q("SELECT id,full_name,role FROM users WHERE active=1 ORDER BY full_name"),
            "roles": security.ROLES}


# ------------------------------------------------------------------------------------------ users
class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_.\-]+$")
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(max_length=200)
    role: str


class UserEdit(BaseModel):
    role: Literal["admin", "manager", "accountant", "sales"] | None = None
    active: bool | None = None
    password: str | None = Field(default=None, max_length=200)


class PermIn(BaseModel):
    role: Literal["manager", "accountant", "sales"]
    permission: str
    allowed: bool


@app.get("/api/users")
def users(user=Depends(require("manage_users"))):
    grants = {(r["role"], r["permission"]): bool(r["allowed"]) for r in db.q("SELECT * FROM user_permissions")}
    return {"users": db.q("SELECT id,username,full_name,role,active,created_at FROM users ORDER BY username"),
            "permissions": [{"code": p, "en": d[1], "ar": d[2], **{r: grants.get((r, p), False) for r in security.ROLES if r != "admin"}} for p, d in security.PERMISSIONS.items()]}


@app.post("/api/users")
def add_user(b: UserIn, user=Depends(require("manage_users"))):
    return {"id": security.create_user(b.username, b.full_name, b.password, b.role, user["username"])}


@app.put("/api/users/{uid}")
def edit_user(uid: int, b: UserEdit, user=Depends(require("manage_users"))):
    if uid == user["id"]:
        raise AppError(400, "You cannot change your own role, status or password here", "لا يمكنك تعديل دورك أو حالتك أو كلمة مرورك من هنا")
    with db.tx() as c:
        u = db.q1("SELECT * FROM users WHERE id=?", (uid,))
        if not u:
            raise not_found()
        if b.role and b.role != u["role"]:
            c.execute("UPDATE users SET role=? WHERE id=?", (b.role, uid))
            db.log(user["username"], "user", uid, "role", field="role", old=u["role"], new=b.role)
        if b.active is not None and b.active != bool(u["active"]):
            c.execute("UPDATE users SET active=? WHERE id=?", (int(b.active), uid))
            db.log(user["username"], "user", uid, "active", field="active", old=bool(u["active"]), new=b.active)
        if b.password:
            security.check_password(b.password)
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (security.hash_password(b.password), uid))
            db.log(user["username"], "user", uid, "password_reset")
        if b.password or b.active is False:
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    return {"ok": True}


@app.put("/api/permissions")
def set_permission(b: PermIn, user=Depends(require("manage_users"))):
    if b.permission not in security.PERMISSIONS:
        raise not_found()
    if b.permission == "manage_users":
        raise AppError(400, "Only administrators manage users and permissions", "إدارة المستخدمين والصلاحيات مقصورة على مدير النظام")
    with db.tx() as c:
        c.execute("UPDATE user_permissions SET allowed=? WHERE role=? AND permission=?", (int(b.allowed), b.role, b.permission))
        db.log(user["username"], "permission", b.role, "update", field=b.permission, new=b.allowed)
    return {"ok": True}


# ---------------------------------------------------------------------------------------- clients
class ContactIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    position: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=200)
    mobile: str | None = Field(default=None, max_length=30)


class ClientIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    cr_number: str | None = Field(default=None, max_length=20)
    vat_number: str | None = Field(default=None, max_length=20)
    incorporation_date: str | None = None
    legal_type: str | None = None
    activity_id: int | None = None
    activity_detail: str | None = Field(default=None, max_length=300)
    website: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=300)
    fiscal_year_end: str | None = None
    branches: int | None = Field(default=None, ge=1, le=10_000)
    locations: int | None = Field(default=None, ge=0, le=10_000)
    annual_revenue: str | None = Field(default=None, max_length=30)
    assigned_to: int | None = None
    contact: ContactIn | None = None


class StatusIn(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=1000)


class ActivityIn(BaseModel):
    kind: Literal["note", "call", "email", "meeting", "whatsapp", "other"]
    text: str = Field(min_length=1, max_length=4000)
    occurred_on: date


def _open(user: dict, cid: int) -> dict:
    c = client_for(user, cid)
    if c["status"] == "closed":
        raise AppError(409, "This client file is closed", "ملف العميل مغلق")
    return c


def _clients(user: dict) -> list[dict]:
    cond, args = security.visible_sql(user)
    rows = db.q(f"""SELECT c.id,c.name,c.cr_number,c.status,c.created_at,b.name_en activity_en,b.name_ar activity_ar,u.full_name assigned,
        a.level,a.completeness,a.confidence,a.status assessment_status,a.hours,k.agreed_monthly_fee,ct.name contact,ct.mobile
        FROM clients c LEFT JOIN business_activities b ON b.id=c.activity_id LEFT JOIN users u ON u.id=c.assigned_to
        LEFT JOIN assessments a ON a.id=(SELECT id FROM assessments WHERE client_id=c.id ORDER BY version DESC LIMIT 1)
        LEFT JOIN contracts k ON k.client_id=c.id AND k.status='signed'
        LEFT JOIN client_contacts ct ON ct.client_id=c.id AND ct.is_primary=1 WHERE {cond} ORDER BY c.id DESC""", args)
    if "view_quotes" not in user["perms"]:
        for r in rows:
            r.pop("agreed_monthly_fee")
    if not {"assess", "review_assessment", "view_pricing"} & user["perms"]:
        for r in rows:
            for k in ("level", "completeness", "confidence", "hours"):
                r.pop(k)
    return rows


@app.get("/api/clients")
def clients(user=Depends(current_user)):
    return _clients(user)


@app.post("/api/clients")
def add_client(b: ClientIn, user=Depends(require("edit_client"))):
    d = b.model_dump(exclude_unset=True)
    return {"id": service.save_client(user, d, d.pop("contact", None))}


@app.put("/api/clients/{cid}")
def edit_client(cid: int, b: ClientIn, user=Depends(require("edit_client"))):
    client_for(user, cid)
    d = b.model_dump(exclude_unset=True)
    service.save_client(user, d, d.pop("contact", None), cid)
    return {"ok": True}


@app.delete("/api/clients/{cid}")
def delete_client(cid: int, user=Depends(require("delete_client"))):
    client_for(user, cid)
    service.delete_client(user, cid)
    return {"ok": True}


@app.get("/api/clients/{cid}")
def client(cid: int, user=Depends(current_user)):
    c = client_for(user, cid)
    contacts = db.q("SELECT * FROM client_contacts WHERE client_id=? ORDER BY is_primary DESC,id", (cid,))
    out = {"client": c, "contact": next((x for x in contacts if x["is_primary"]), None), "contacts": [x for x in contacts if not x["is_primary"]],
           "history": db.q("SELECT * FROM client_status_history WHERE client_id=? ORDER BY id DESC", (cid,)),
           "activity": db.q("SELECT * FROM client_activity WHERE client_id=? ORDER BY occurred_on DESC,id DESC", (cid,)),
           "link": db.q1("SELECT created_by,created_at,expires_at,submitted_at FROM questionnaire_links WHERE client_id=? AND revoked_at IS NULL ORDER BY id DESC LIMIT 1", (cid,))}
    if "view_quotes" in user["perms"]:
        out["contracts"] = db.q("SELECT k.*,q.reference FROM contracts k JOIN quotations q ON q.id=k.quotation_id WHERE k.client_id=? ORDER BY k.id DESC", (cid,))
    return out


@app.post("/api/clients/{cid}/contacts")
def add_contact(cid: int, b: ContactIn, user=Depends(require("edit_client"))):
    client_for(user, cid)
    service.add_contact(user, cid, b.model_dump())
    return {"ok": True}


@app.delete("/api/clients/{cid}/contacts/{kid}")
def del_contact(cid: int, kid: int, user=Depends(require("edit_client"))):
    client_for(user, cid)
    with db.tx() as c:
        old = db.q1("SELECT name,position,email,mobile FROM client_contacts WHERE id=? AND client_id=? AND is_primary=0", (kid, cid))
        if not old:
            raise not_found()
        c.execute("DELETE FROM client_contacts WHERE id=?", (kid,))
        db.log(user["username"], "contact", kid, "delete", client_id=cid, old=old)
    return {"ok": True}


@app.post("/api/clients/{cid}/status")
def move(cid: int, b: StatusIn, user=Depends(require("edit_client"))):
    service.manual_move(user, client_for(user, cid), b.status, b.note)
    return {"ok": True}


@app.post("/api/clients/{cid}/activity")
def add_activity(cid: int, b: ActivityIn, user=Depends(require("edit_client"))):
    client_for(user, cid)
    with db.tx() as c:
        aid = c.execute("INSERT INTO client_activity(client_id,kind,text,occurred_on,user,ts) VALUES (?,?,?,?,?,?)",
                        (cid, b.kind, b.text.strip(), b.occurred_on.isoformat(), user["username"], db.now())).lastrowid
        db.log(user["username"], "activity", aid, "create", client_id=cid, new=b.model_dump())
    return {"ok": True}


# ---------------------------------------------------------------------------------- questionnaire
class BankIn(BaseModel):
    bank_name: str = Field(max_length=120)
    account_masked: str | None = Field(default=None, max_length=40)
    currency: str = Field(default="SAR", max_length=3)
    incoming: int | None = Field(default=None, ge=0, le=10_000_000)
    outgoing: int | None = Field(default=None, ge=0, le=10_000_000)


class KycIn(BaseModel):
    answers: dict[str, bool | int | str | None] = {}
    banks: list[BankIn] | None = Field(default=None, max_length=200)


class ServiceIn(BaseModel):
    required: bool
    frequency: str
    responsibility: str | None = None
    extra_work: str | None = Field(default=None, max_length=1000)


def _save_kyc(actor: str, cid: int, b: KycIn) -> None:
    with db.tx():
        service.save_answers(actor, cid, b.answers)
        if b.banks is not None:
            service.save_banks(actor, cid, [x.model_dump() for x in b.banks])


@app.get("/api/clients/{cid}/kyc")
def kyc(cid: int, user=Depends(current_user)):
    client_for(user, cid)
    inp = service.snapshot(cid)
    miss, pct, _ = workload.missing_inputs(inp)
    return {"answers": service.answers(cid), "banks": service.banks(cid), "services": service.services(cid), "missing": miss,
            "completeness": pct, "alerts": workload.alerts(inp, workload.volumes(inp))}


@app.put("/api/clients/{cid}/kyc")
def save_kyc(cid: int, b: KycIn, user=Depends(require("edit_kyc"))):
    _open(user, cid)
    _save_kyc(user["username"], cid, b)
    return {"ok": True}


@app.put("/api/clients/{cid}/services")
def save_services(cid: int, b: dict[str, ServiceIn], user=Depends(require("edit_kyc"))):
    _open(user, cid)
    service.save_services(user, cid, {k: v.model_dump() for k, v in b.items()})
    return {"ok": True}


@app.post("/api/clients/{cid}/kyc/complete")
def kyc_complete(cid: int, user=Depends(require("edit_kyc"))):
    _open(user, cid)
    service.complete_questionnaire(user, cid)
    return {"ok": True}


@app.post("/api/clients/{cid}/link")
def make_link(cid: int, user=Depends(require("send_questionnaire"))):
    _open(user, cid)
    return service.create_link(user, cid)


@app.delete("/api/clients/{cid}/link")
def revoke_link(cid: int, user=Depends(require("send_questionnaire"))):
    client_for(user, cid)
    with db.tx() as c:
        c.execute("UPDATE questionnaire_links SET revoked_at=? WHERE client_id=? AND revoked_at IS NULL", (db.now(), cid))
        db.log(user["username"], "questionnaire_link", cid, "revoke", client_id=cid)
    return {"ok": True}


@app.get("/api/public/questionnaire")
def public_get(x_link_token: str | None = Header(default=None)):
    l = service.link_client(x_link_token)
    lab = {k: {"en": v[0], "ar": v[1]} for k, v in qn.SECTIONS.items()}
    questions = [{**q, "critical_for": []} for q in qn.QUESTIONS]
    return {"client": l["name"], "sections": lab, "questions": questions, "answers": service.answers(l["client_id"]), "banks": service.banks(l["client_id"])}


@app.put("/api/public/questionnaire")
def public_save(b: KycIn, x_link_token: str | None = Header(default=None)):
    l = service.link_client(x_link_token)
    _save_kyc(f"client-link:{l['id']}", l["client_id"], b)
    return {"ok": True}


@app.post("/api/public/questionnaire/submit")
def public_submit(x_link_token: str | None = Header(default=None)):
    with db.tx() as c:
        l = service.link_client(x_link_token)
        c.execute("UPDATE questionnaire_links SET submitted_at=? WHERE id=?", (db.now(), l["id"]))
        db.log(f"client-link:{l['id']}", "kyc", l["client_id"], "submit", client_id=l["client_id"])
    return {"ok": True}


# -------------------------------------------------------------------------------------- documents
_MAGIC = {".pdf": b"%PDF-", ".xlsx": b"PK\x03\x04", ".docx": b"PK\x03\x04", ".xls": b"\xd0\xcf\x11\xe0", ".png": b"\x89PNG", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}


def _read_upload(up: UploadFile, allowed) -> tuple[str, str, bytes]:
    name = re.sub(r"[^\w .()\-]+", "_", os.path.basename(up.filename or "file"))[-150:]
    ext = Path(name).suffix.lower()
    data = up.file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise AppError(413, "The file is too large", "حجم الملف أكبر من المسموح")
    ok = ext in allowed and data and (data.startswith(_MAGIC[ext]) if ext in _MAGIC else b"\x00" not in data[:4096])
    if not ok:
        raise AppError(400, f"File type not accepted or content does not match: {name}", f"نوع الملف غير مقبول أو محتواه لا يطابق امتداده: {name}")
    return name, ext, data


def _write(folder: Path, ext: str, data: bytes) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{uuid.uuid4().hex}{ext}"
    p.write_bytes(data)
    os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    return str(p.relative_to(config.UPLOAD_DIR))


@app.get("/api/clients/{cid}/documents")
def documents(cid: int, user=Depends(current_user)):
    client_for(user, cid)
    return {"files": db.q("SELECT id,doc_type,original_name,size,waived_reason,uploaded_by,uploaded_at FROM documents WHERE client_id=? AND deleted_at IS NULL ORDER BY id DESC", (cid,)),
            "checklist": workload.documents(service.snapshot(cid))}


@app.post("/api/clients/{cid}/documents")
def upload_document(cid: int, doc_type: str = Form(), file: UploadFile = File(), user=Depends(require("upload_documents"))):
    client_for(user, cid)
    if doc_type not in cat.DOC_TYPES:
        raise not_found()
    name, ext, data = _read_upload(file, {*_MAGIC, ".csv"})
    path, sha = _write(config.UPLOAD_DIR / f"C{cid}", ext, data), hashlib.sha256(data).hexdigest()
    with db.tx() as c:
        did = c.execute("INSERT INTO documents(client_id,doc_type,original_name,stored_path,sha256,size,uploaded_by,uploaded_at) VALUES (?,?,?,?,?,?,?,?)",
                        (cid, doc_type, name, path, sha, len(data), user["username"], db.now())).lastrowid
        db.log(user["username"], "document", did, "upload", client_id=cid, new={"type": doc_type, "name": name, "sha256": sha})
    return {"id": did}


@app.post("/api/clients/{cid}/documents/waive")
def waive_document(cid: int, doc_type: str = Form(), reason: str = Form(min_length=3, max_length=500), user=Depends(require("waive_documents"))):
    client_for(user, cid)
    if doc_type not in cat.DOC_TYPES:
        raise not_found()
    with db.tx() as c:
        did = c.execute("INSERT INTO documents(client_id,doc_type,waived_reason,uploaded_by,uploaded_at) VALUES (?,?,?,?,?)", (cid, doc_type, reason, user["username"], db.now())).lastrowid
        db.log(user["username"], "document", did, "waive", client_id=cid, new=doc_type, note=reason)
    return {"id": did}


def _doc(user: dict, did: int) -> dict:
    d = db.q1("SELECT * FROM documents WHERE id=? AND deleted_at IS NULL", (did,))
    if not d:
        raise not_found()
    client_for(user, d["client_id"])
    return d


@app.get("/api/documents/{did}/file")
def get_document(did: int, user=Depends(current_user)):
    d = _doc(user, did)
    if not d["stored_path"]:
        raise not_found()
    db.log(user["username"], "document", did, "download", client_id=d["client_id"])
    return FileResponse(config.UPLOAD_DIR / d["stored_path"], filename=d["original_name"], media_type="application/octet-stream")


@app.delete("/api/documents/{did}")
def delete_document(did: int, user=Depends(require("upload_documents"))):
    d = _doc(user, did)
    if not d["stored_path"] and "waive_documents" not in user["perms"]:
        raise security.forbidden()
    with db.tx() as c:
        c.execute("UPDATE documents SET deleted_at=? WHERE id=?", (db.now(), did))
        db.log(user["username"], "document", did, "delete", client_id=d["client_id"], old=d["original_name"] or d["waived_reason"])
    return {"ok": True}


# ------------------------------------------------------------------------------------ assessments
class ReviewIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=2000)


class OverrideIn(BaseModel):
    driver: str
    volume: str | None = Field(default=None, max_length=20)
    reason: str | None = Field(default=None, max_length=500)


class HoursIn(BaseModel):
    hours: str | None = Field(default=None, max_length=20)
    reason: str | None = Field(default=None, max_length=500)


def _assessment(user: dict, aid: int) -> dict:
    a = service.get_assessment(aid)
    client_for(user, a["client_id"])
    return a


@app.get("/api/clients/{cid}/assessments")
def assessments(cid: int, user=Depends(current_user)):
    if not {"assess", "review_assessment", "view_pricing"} & user["perms"]:
        raise security.forbidden()
    client_for(user, cid)
    rows = db.q("SELECT id,version,status,level,score,hours,completeness,confidence,created_by,created_at,reviewed_by,reviewed_at FROM assessments WHERE client_id=? ORDER BY version DESC", (cid,))
    cur = service.latest_assessment(cid)
    if not cur:
        return {"versions": [], "current": None}
    res = db.load(cur["result"])
    return {"versions": rows, "current": {**{k: v for k, v in cur.items() if k not in ("inputs", "result")}, "result": res, "stale": service.is_stale(cur),
                                          "blockers": workload.blockers(res), "rules_approved": bool(pricing.config()["complexity_approved"])}}


@app.post("/api/clients/{cid}/assessments")
def run_assessment(cid: int, user=Depends(require("assess"))):
    _open(user, cid)
    return {"id": service.run_assessment(user, cid)}


@app.post("/api/assessments/{aid}/complete")
def complete_assessment(aid: int, user=Depends(require("assess"))):
    _open(user, _assessment(user, aid)["client_id"])
    service.complete_assessment(user, aid)
    return {"ok": True}


@app.post("/api/assessments/{aid}/review")
def review_assessment(aid: int, b: ReviewIn, user=Depends(require("review_assessment"))):
    _open(user, _assessment(user, aid)["client_id"])
    service.review_assessment(user, aid, b.approve, b.note)
    return {"ok": True}


@app.put("/api/assessments/{aid}/override")
def override(aid: int, b: OverrideIn, user=Depends(require("review_assessment"))):
    _open(user, _assessment(user, aid)["client_id"])
    service.override_volume(user, aid, b.driver, b.volume, b.reason)
    return {"ok": True}


@app.put("/api/assessments/{aid}/hours")
def adjust(aid: int, b: HoursIn, user=Depends(require("review_assessment"))):
    _open(user, _assessment(user, aid)["client_id"])
    service.adjust_hours(user, aid, b.hours, b.reason)
    return {"ok": True}


def _file(data: bytes, name: str, kind: str) -> Response:
    media = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[kind]
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}.{kind}"'})


Lang = Literal["ar", "en"]


@app.get("/api/assessments/{aid}/pdf")
def assessment_pdf(aid: int, lang: Lang = "ar", user=Depends(current_user)):
    if not {"assess", "review_assessment"} & user["perms"]:
        raise security.forbidden()
    a = _assessment(user, aid)
    return _file(reports.assessment_pdf(client_for(user, a["client_id"]), a, pricing.config()["settings"], lang), f"assessment-{a['client_id']}-v{a['version']}", "pdf")


# ---------------------------------------------------------------------------------------- pricing
@app.get("/api/clients/{cid}/pricing")
def client_pricing(cid: int, discount: str | None = None, user=Depends(require("view_pricing"))):
    client_for(user, cid)
    cfg, a = pricing.config(), service.latest_assessment(cid)
    if not a:
        return {"pricing": None, "blockers": service.not_quotable(None, cfg)}
    res = db.load(a["result"])
    return {"pricing": service.price(a, service._discount(discount, cfg), cfg), "blockers": service.not_quotable(a, cfg), "volumes": res["volumes"],
            "confidence": a["confidence"], "alerts": res["alerts"], "version": a["version"], "max_discount": cfg["settings"]["max_discount_pct"]}


@app.get("/api/clients/{cid}/pricing.xlsx")
def pricing_xlsx(cid: int, lang: Lang = "ar", discount: str | None = None, user=Depends(require("view_pricing"))):
    c, cfg, a = client_for(user, cid), pricing.config(), service.latest_assessment(cid)
    if not a:
        raise not_found()
    return _file(reports.pricing_xlsx(c["name"], service.price(a, service._discount(discount, cfg), cfg), lang), f"pricing-{cid}", "xlsx")


class TierIn(BaseModel):
    to_qty: int | None = Field(default=None, ge=1, le=100_000_000)
    rate: str = Field(max_length=20)


class DriverIn(BaseModel):
    method: Literal["graduated", "volume"]
    unit_size: int = Field(ge=1, le=1_000_000)
    minutes_per_unit: str | None = Field(default=None, max_length=20)
    tiers: list[TierIn] = Field(max_length=50)


class ServiceFee(BaseModel):
    fee: str | None = Field(default=None, max_length=20)
    fixed_hours: str | None = Field(default=None, max_length=20)


class FactorIn(BaseModel):
    metric: str
    min_value: int = Field(ge=1, le=100_000_000)
    points: int = Field(ge=0, le=100)


class LevelIn(BaseModel):
    level: str
    min_score: int = Field(ge=0, le=1000)
    price_multiplier: str | None = Field(default=None, max_length=10)
    hours_multiplier: str = Field(max_length=10)


class ComplexityIn(BaseModel):
    factors: list[FactorIn] = Field(max_length=300)
    levels: list[LevelIn]


@app.get("/api/config")
def get_config(user=Depends(require("manage_pricing"))):
    cfg = pricing.config()
    return {**cfg, "fields": [{"key": k, "type": v[0], "en": v[1], "ar": v[2], "group": v[3], "needed": v[4]} for k, v in cat.SETTINGS.items()],
            "driver_info": {k: {"en": v[0], "ar": v[1], "unit_en": v[2], "unit_ar": v[3], "section": v[5], "services": v[4]} for k, v in cat.DRIVERS.items()}}


@app.put("/api/config/settings")
def put_settings(b: dict[str, str | None], user=Depends(require("manage_pricing"))):
    clean = {}
    for k, v in b.items():
        if k not in cat.SETTINGS:
            raise not_found()
        kind, en, ar = cat.SETTINGS[k][:3]
        if kind in ("money", "pct", "margin", "int"):
            v = service.dec(v, en, ar, hi={"money": D(10) ** 9, "pct": D(100), "margin": D("99.99"), "int": D(365)}[kind], places=0 if kind == "int" else 2)
        else:
            v = (v or "").strip()[:4000] or None
        clean[k] = v
    with db.tx() as c:
        old = {r["key"]: r["value"] for r in db.q("SELECT key,value FROM pricing_config")}
        for k, v in clean.items():
            if old[k] != v:
                c.execute("UPDATE pricing_config SET value=?,updated_by=?,updated_at=? WHERE key=?", (v, user["username"], db.now(), k))
                db.log(user["username"], "pricing_config", k, "update", field=k, old=old[k], new=v)
    return {"ok": True}


@app.put("/api/config/services")
def put_services(b: dict[str, ServiceFee], user=Depends(require("manage_pricing"))):
    with db.tx() as c:
        for code, x in b.items():
            old = db.q1("SELECT fee,fixed_hours,name_en,name_ar FROM services WHERE code=?", (code,))
            if not old:
                raise not_found()
            new = {"fee": service.dec(x.fee, old["name_en"], old["name_ar"]), "fixed_hours": service.dec(x.fixed_hours, old["name_en"], old["name_ar"], hi=D(10_000))}
            for k, v in new.items():
                if old[k] != v:
                    c.execute(f"UPDATE services SET {k}=? WHERE code=?", (v, code))
                    db.log(user["username"], "service", code, "update", field=k, old=old[k], new=v)
    return {"ok": True}


@app.put("/api/config/drivers/{code}")
def put_driver(code: str, b: DriverIn, user=Depends(require("manage_pricing"))):
    if code not in cat.DRIVERS:
        raise not_found()
    en, ar = cat.DRIVERS[code][:2]
    minutes = service.dec(b.minutes_per_unit, en, ar, hi=D(100_000))
    tiers, prev = [], 0
    for i, t in enumerate(b.tiers):
        rate = service.dec(t.rate, f"{en}: rate", f"{ar}: السعر", places=4)
        last = i == len(b.tiers) - 1
        if rate is None or (t.to_qty is None and not last) or (t.to_qty is not None and t.to_qty <= prev):
            raise AppError(422, f"{en}: each tier needs a rate and a limit above the previous tier; only the last tier may be open-ended",
                           f"{ar}: تحتاج كل شريحة إلى سعر وحد أعلى أكبر من الشريحة السابقة، والشريحة الأخيرة فقط يمكن أن تكون مفتوحة")
        tiers.append((code, prev + 1, t.to_qty, rate))
        prev = t.to_qty or prev
    with db.tx() as c:
        view = lambda: {**db.q1("SELECT method,unit_size,minutes_per_unit FROM pricing_drivers WHERE code=?", (code,)),
                        "tiers": db.q("SELECT from_qty,to_qty,rate FROM pricing_tiers WHERE driver=? ORDER BY from_qty", (code,))}
        old = view()
        c.execute("UPDATE pricing_drivers SET method=?,unit_size=?,minutes_per_unit=? WHERE code=?", (b.method, b.unit_size, minutes, code))
        c.execute("DELETE FROM pricing_tiers WHERE driver=?", (code,))
        c.executemany("INSERT INTO pricing_tiers(driver,from_qty,to_qty,rate) VALUES (?,?,?,?)", tiers)
        if old != view():
            db.log(user["username"], "pricing_tiers", code, "update", old=old, new=view())
    return {"ok": True}


def _set_rules_approval(c, value: dict | None) -> None:
    c.execute("UPDATE pricing_config SET value=? WHERE key='complexity_approved'", (None if value is None else db.dump(value),))


@app.put("/api/config/complexity")
def put_complexity(b: ComplexityIn, user=Depends(require("manage_pricing"))):
    lv = {x.level: x for x in b.levels}
    order = [lv[k].min_score for k in cat.LEVELS] if set(lv) == set(cat.LEVELS) and len(b.levels) == 4 else [1]
    if order[0] != 0 or any(a >= z for a, z in zip(order, order[1:])):
        raise AppError(422, "Level scores must start at 0 and increase from one level to the next", "يجب أن تبدأ درجات المستويات من 0 وتتزايد من مستوى إلى التالي")
    if any(f.metric not in cat.METRICS for f in b.factors) or len({(f.metric, f.min_value) for f in b.factors}) != len(b.factors):
        raise AppError(422, "Complexity factors contain an unknown or repeated entry", "عوامل التعقيد تحتوي على عنصر غير معروف أو مكرر")
    rows = []
    for k, x in lv.items():
        pm, hm = (service.dec(v, "multiplier", "المعامل", hi=D(100), places=4) for v in (x.price_multiplier, x.hours_multiplier))
        if hm is None or D(hm) == 0 or (pm is not None and D(pm) == 0):
            raise AppError(422, "Multipliers must be above zero", "يجب أن تكون المعاملات أكبر من صفر")
        rows.append((x.min_score, pm, hm, k))
    with db.tx() as c:
        rules = lambda: (db.q("SELECT metric,min_value,points FROM complexity_factors ORDER BY metric,min_value"), db.q("SELECT level,min_score FROM complexity_levels ORDER BY sort"))
        full = lambda: {"factors": rules()[0], "levels": db.q("SELECT level,min_score,price_multiplier,hours_multiplier FROM complexity_levels ORDER BY sort")}
        old_rules, old = rules(), full()
        c.execute("DELETE FROM complexity_factors")
        c.executemany("INSERT INTO complexity_factors(metric,min_value,points) VALUES (?,?,?)", [(f.metric, f.min_value, f.points) for f in b.factors])
        c.executemany("UPDATE complexity_levels SET min_score=?,price_multiplier=?,hours_multiplier=? WHERE level=?", rows)
        if full() != old:
            db.log(user["username"], "complexity", None, "update", old=old, new=full())
        if rules() != old_rules:
            _set_rules_approval(c, None)   # changed scoring rules need a fresh approval
    return {"ok": True}


@app.post("/api/config/complexity/approve")
def approve_complexity(user=Depends(require("manage_pricing"))):
    with db.tx() as c:
        _set_rules_approval(c, {"by": user["username"], "at": db.now()})
        db.log(user["username"], "complexity", None, "approve")
    return {"ok": True}


@app.post("/api/config/logo")
def upload_logo(file: UploadFile = File(), user=Depends(require("manage_pricing"))):
    name, ext, data = _read_upload(file, {".png", ".jpg", ".jpeg"})
    try:
        reports.ImageReader(io.BytesIO(data)).getSize()
    except Exception:
        raise AppError(400, "The image cannot be read", "تعذرت قراءة الصورة") from None
    path = _write(config.UPLOAD_DIR / "brand", ext, data)   # earlier logos stay on disk: issued quotes refer to them
    with db.tx() as c:
        c.execute("UPDATE pricing_config SET value=?,updated_by=?,updated_at=? WHERE key='logo_path'", (path, user["username"], db.now()))
        db.log(user["username"], "pricing_config", "logo_path", "update", new=name)
    return {"ok": True}


class BizActivity(BaseModel):
    name_en: str = Field(min_length=2, max_length=80)
    name_ar: str = Field(min_length=2, max_length=80)


@app.post("/api/activities")
def add_activity_type(b: BizActivity, user=Depends(require("manage_pricing"))):
    with db.tx() as c:
        if db.q1("SELECT 1 FROM business_activities WHERE name_en=? COLLATE NOCASE OR name_ar=?", (b.name_en.strip(), b.name_ar.strip())):
            raise AppError(409, "This activity already exists", "النشاط موجود من قبل")
        i = c.execute("INSERT INTO business_activities(name_en,name_ar) VALUES (?,?)", (b.name_en.strip(), b.name_ar.strip())).lastrowid
        db.log(user["username"], "business_activity", i, "create", new=b.model_dump())
    return {"id": i}


@app.put("/api/activities/{i}")
def toggle_activity_type(i: int, active: bool, user=Depends(require("manage_pricing"))):
    with db.tx() as c:
        if not c.execute("UPDATE business_activities SET active=? WHERE id=?", (int(active), i)).rowcount:
            raise not_found()
        db.log(user["username"], "business_activity", i, "active", new=active)
    return {"ok": True}


# ------------------------------------------------------------------------------------- quotations
class QuoteIn(BaseModel):
    language: Literal["ar", "en", "both"]
    contract_months: int = Field(ge=1, le=60)
    discount_pct: str | None = Field(default=None, max_length=10)
    notes_ar: str | None = Field(default=None, max_length=2000)
    notes_en: str | None = Field(default=None, max_length=2000)


class ItemsIn(BaseModel):
    ids: list[int] = Field(max_length=500)
    reviewed: bool


class NoteIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class DecisionIn(BaseModel):
    accepted: bool
    start_date: date | None = None
    note: str | None = Field(default=None, max_length=1000)


def _quote(user: dict, qid: int) -> dict:
    q = service.get_quote(qid)
    client_for(user, q["client_id"])
    return q


def _items(qid: int) -> list[dict]:
    return db.q("SELECT * FROM quotation_items WHERE quotation_id=? ORDER BY sort", (qid,))


@app.get("/api/quotes")
def quotes(client_id: int | None = None, user=Depends(require("view_quotes"))):
    cond, args = security.visible_sql(user)
    if client_id is not None:
        cond, args = f"{cond} AND c.id=?", [*args, client_id]
    return db.q(f"SELECT q.id,q.reference,q.client_id,c.name client,q.status,q.quote_date,q.valid_until,q.contract_months,q.language,q.discount_pct,q.monthly_fee,q.monthly_total,"
                f"q.one_time_total,q.contract_total,q.created_by,q.approved_by FROM quotations q JOIN clients c ON c.id=q.client_id WHERE {cond} ORDER BY q.id DESC", args)


@app.post("/api/clients/{cid}/quotes")
def create_quote(cid: int, b: QuoteIn, user=Depends(require("create_quote"))):
    _open(user, cid)
    return {"id": service.create_quote(user, cid, b.model_dump())}


@app.get("/api/quotes/{qid}")
def quote(qid: int, user=Depends(require("view_quotes"))):
    q = _quote(user, qid)
    p = db.load(q.pop("snapshot"))["pricing"]
    out = {**q, "client": client_for(user, q["client_id"])["name"], "items": _items(qid), "totals": p["totals"], "level": p["level"], "multiplier": p["multiplier"], "vat_rate": p["vat_rate"]}
    if "view_pricing" in user["perms"]:
        out["margin"] = p["margin"]
    return out


@app.post("/api/quotes/{qid}/items")
def quote_items(qid: int, b: ItemsIn, user=Depends(require("create_quote"))):
    _quote(user, qid)
    service.review_items(user, qid, b.ids, b.reviewed)
    return {"ok": True}


@app.post("/api/quotes/{qid}/submit")
def quote_submit(qid: int, user=Depends(require("create_quote"))):
    _open(user, _quote(user, qid)["client_id"])
    service.submit_quote(user, qid)
    return {"ok": True}


@app.post("/api/quotes/{qid}/approve")
def quote_approve(qid: int, b: ReviewIn, user=Depends(require("approve_quote"))):
    _open(user, _quote(user, qid)["client_id"])
    service.approve_quote(user, qid, b.approve, b.note)
    return {"ok": True}


@app.post("/api/quotes/{qid}/send")
def quote_send(qid: int, user=Depends(require("track_quotes"))):
    _open(user, _quote(user, qid)["client_id"])
    service.send_quote(user, qid)
    return {"ok": True}


@app.post("/api/quotes/{qid}/withdraw")
def quote_withdraw(qid: int, b: NoteIn, user=Depends(require("create_quote"))):
    _open(user, _quote(user, qid)["client_id"])
    service.withdraw_quote(user, qid, b.note)
    return {"ok": True}


@app.post("/api/quotes/{qid}/decision")
def quote_decision(qid: int, b: DecisionIn, user=Depends(require("track_quotes"))):
    _open(user, _quote(user, qid)["client_id"])
    service.decide_quote(user, qid, b.accepted, b.start_date, b.note)
    return {"ok": True}


@app.get("/api/quotes/{qid}/pdf")
def quote_pdf(qid: int, user=Depends(require("view_quotes"))):
    q = _quote(user, qid)
    return _file(reports.quote_pdf(q, _items(qid)), q["reference"], "pdf")


@app.get("/api/quotes/{qid}/xlsx")
def quote_xlsx(qid: int, lang: Lang = "ar", user=Depends(require("view_quotes"))):
    q = _quote(user, qid)
    s = db.load(q["snapshot"])
    return _file(reports.pricing_xlsx(s["client"]["name"], s["pricing"], lang, q["contract_months"]), q["reference"], "xlsx")


# ----------------------------------------------------------------------------- dashboard, reports
@app.get("/api/dashboard")
def dashboard(user=Depends(current_user)):
    return service.dashboard(user, *security.visible_sql(user))


@app.get("/api/reports/clients.xlsx")
def clients_xlsx(lang: Lang = "ar", user=Depends(current_user)):
    ar = lang == "ar"
    rows = _clients(user)
    cols = [("name", "Client", "العميل"), ("cr_number", "CR", "السجل التجاري"), (f"activity_{lang}", "Activity", "النشاط"), ("status", "Status", "الحالة"),
            ("contact", "Contact", "جهة الاتصال"), ("mobile", "Mobile", "الجوال"), ("assigned", "Assigned to", "المسؤول"), ("level", "Complexity", "التعقيد"),
            ("completeness", "Completeness %", "الاكتمال ٪"), ("hours", "Monthly hours", "الساعات الشهرية"), ("agreed_monthly_fee", "Agreed monthly fee (SAR, excl. VAT)", "الأتعاب الشهرية المتفق عليها (ريال، دون الضريبة)")]
    cols = [c for c in cols if not rows or c[0] in rows[0]]
    show = lambda r, k: (cat.STATUSES[r[k]][ar] if k == "status" else cat.LEVELS[r[k]][ar] if k == "level" and r[k] else
                         D(r[k]) if k in ("hours", "agreed_monthly_fee") and r[k] is not None else r[k])
    return _file(reports.table_xlsx("العملاء" if ar else "Clients", [c[2 if ar else 1] for c in cols], [[show(r, c[0]) for c in cols] for r in rows], lang), "clients", "xlsx")


@app.get("/api/reports/quotes.xlsx")
def quotes_xlsx(lang: Lang = "ar", user=Depends(require("view_quotes"))):
    ar = lang == "ar"
    heads = [("Reference", "رقم العرض"), ("Client", "العميل"), ("Status", "الحالة"), ("Date", "التاريخ"), ("Valid until", "سارٍ حتى"), ("Monthly (excl. VAT)", "الشهري (دون الضريبة)"),
             ("Monthly (incl. VAT)", "الشهري (شامل الضريبة)"), ("One-time (incl. VAT)", "لمرة واحدة (شامل الضريبة)"), ("Contract value (incl. VAT)", "قيمة العقد (شاملة الضريبة)")]
    rows = [[q["reference"], q["client"], cat.QUOTE_STATUSES[q["status"]][ar], q["quote_date"], q["valid_until"], D(q["monthly_fee"]), D(q["monthly_total"]),
             D(q["one_time_total"]), D(q["contract_total"])] for q in quotes(None, user)]
    return _file(reports.table_xlsx("عروض الأسعار" if ar else "Quotes", [h[ar] for h in heads], rows, lang), "quotes", "xlsx")


def _audit(client_id: int | None, search: str | None, limit: int) -> list[dict]:
    cond, args = ["1=1"], []
    if client_id:
        cond.append("a.client_id=?")
        args.append(client_id)
    if search:
        codes = labels.codes_matching(search)
        marks = ",".join("?" * len(codes))
        cond.append(f"(a.user LIKE ? OR c.name LIKE ? OR a.entity IN ({marks}) OR a.action IN ({marks}) OR a.field IN ({marks}) OR a.entity_id IN ({marks}))")
        args += [f"%{search}%"] * 2 + codes * 4
    return db.q(f"SELECT a.*,c.name client FROM audit_logs a LEFT JOIN clients c ON c.id=a.client_id WHERE {' AND '.join(cond)} ORDER BY a.id DESC LIMIT ?", [*args, limit])


@app.get("/api/audit")
def audit(client_id: int | None = None, search: str | None = None, lang: Lang = "ar", user=Depends(require("view_audit"))):
    return labels.audit(_audit(client_id, search, 300), lang)


@app.get("/api/reports/audit.xlsx")
def audit_xlsx(client_id: int | None = None, search: str | None = None, lang: Lang = "ar", user=Depends(require("view_audit"))):
    cols = [("ts", "Time (UTC)", "الوقت (UTC)"), ("user", "User", "المستخدم"), ("client", "Client", "العميل"), ("action", "Action", "الإجراء"), ("field", "Item", "البند"),
            ("before", "Before", "قبل"), ("after", "After", "بعد"), ("note", "Note", "ملاحظة")]
    i = int(lang == "ar")
    rows = [[(r[k] or "")[:19].replace("T", " ") if k == "ts" else (r[k] or "")[:2000] for k, *_ in cols] for r in labels.audit(_audit(client_id, search, 50_000), lang)]
    return _file(reports.table_xlsx(("Audit trail", "سجل التدقيق")[i], [c[1 + i] for c in cols], rows, lang), "audit-trail", "xlsx")


# ------------------------------------------------------------------------------------- static pages
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/q", include_in_schema=False)
def client_page():
    return FileResponse(STATIC / "client.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
