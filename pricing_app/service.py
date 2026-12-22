"""Business operations: clients, questionnaire, assessments, quotations and contracts."""
from __future__ import annotations

import hashlib
import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, InvalidOperation

from . import catalog as cat, config, db, pricing, questionnaire as qn, workload
from .errors import AppError, not_found

CLIENT_FIELDS = ("name", "cr_number", "vat_number", "incorporation_date", "legal_type", "activity_id", "activity_detail", "website",
                 "address", "fiscal_year_end", "branches", "locations", "annual_revenue", "assigned_to")
CONTRACTED = ("contract_signed", "active", "on_hold")
OPEN_QUOTES = ("draft", "pending_approval", "approved")


def dec(v, en: str, ar: str, *, hi: D = D("1000000000"), places: int = 2) -> str | None:
    """Validated non-negative decimal as text; None/'' means 'not set' (never zero)."""
    if v is None or str(v).strip() == "":
        return None
    try:
        x = D(str(v).strip().replace(",", ""))
    except InvalidOperation:
        x = D("NaN")
    if not x.is_finite() or x < 0 or x > hi or x != round(x, places):
        raise AppError(422, f"Invalid value: {en}", f"قيمة غير صحيحة: {ar}")
    return workload.s(x)


def name_key(name: str) -> str:
    t = unicodedata.normalize("NFKC", name).casefold()
    t = re.sub(r"[\u064b-\u0652\u0640]", "", t).translate(str.maketrans("أإآىة", "ااايه"))
    return re.sub(r"[\W_]+", "", t)


# ---------------------------------------------------------------------------------------- clients
def save_client(user: dict, data: dict, contact: dict | None, cid: int | None = None) -> int:
    data = {k: (v.strip() or None if isinstance(v, str) else v) for k, v in data.items() if k in CLIENT_FIELDS}
    if cid is None or "name" in data:
        if not data.get("name") or not name_key(data["name"]):
            raise AppError(422, "Company name is required", "اسم الشركة مطلوب")
    if data.get("cr_number") and not re.fullmatch(r"\d{10}", data["cr_number"]):
        raise AppError(422, "Commercial registration number must be 10 digits", "رقم السجل التجاري يجب أن يتكون من 10 أرقام")
    if data.get("vat_number") and not re.fullmatch(r"3\d{13}3", data["vat_number"]):
        raise AppError(422, "VAT number must be 15 digits, starting and ending with 3", "الرقم الضريبي يتكون من 15 رقمًا ويبدأ وينتهي بالرقم 3")
    if data.get("fiscal_year_end") and not re.fullmatch(r"(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", data["fiscal_year_end"]):
        raise AppError(422, "Financial year-end must be MM-DD", "نهاية السنة المالية تكتب بصيغة شهر-يوم (MM-DD)")
    if data.get("incorporation_date"):
        try:
            data["incorporation_date"] = date.fromisoformat(data["incorporation_date"]).isoformat()
        except ValueError:
            raise AppError(422, "Invalid incorporation date", "تاريخ التأسيس غير صحيح") from None
    if data.get("legal_type") and data["legal_type"] not in cat.LEGAL_TYPES:
        raise AppError(422, "Invalid legal entity type", "نوع المنشأة غير صحيح")
    if data.get("activity_id") and not db.q1("SELECT 1 FROM business_activities WHERE id=?", (data["activity_id"],)):
        raise AppError(422, "Invalid business activity", "النشاط الاقتصادي غير صحيح")
    if data.get("assigned_to") and not db.q1("SELECT 1 FROM users WHERE id=? AND active=1", (data["assigned_to"],)):
        raise AppError(422, "Invalid assigned user", "المستخدم المسؤول غير صحيح")
    if "annual_revenue" in data:
        data["annual_revenue"] = dec(data["annual_revenue"], "annual revenue", "الإيرادات السنوية", hi=D(10) ** 13)
    with db.tx() as c:
        dup = lambda col, v: db.q1(f"SELECT id,name FROM clients WHERE {col}=? AND deleted_at IS NULL AND id IS NOT ?", (v, cid))
        if data.get("cr_number") and dup("cr_number", data["cr_number"]):
            raise AppError(409, "A client with this commercial registration already exists", "يوجد عميل مسجل بنفس رقم السجل التجاري")
        if data.get("name"):
            data["name_key"] = name_key(data["name"])
            if dup("name_key", data["name_key"]):
                raise AppError(409, "A client with this name already exists", "يوجد عميل مسجل بنفس الاسم")
        ts = db.now()
        if cid is None:
            row = {**data, "created_by": user["id"], "created_at": ts, "updated_at": ts}
            cid = c.execute(f"INSERT INTO clients({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values())).lastrowid
            db.log(user["username"], "client", cid, "create", client_id=cid, new=data)
            c.execute("INSERT INTO client_status_history(client_id,new_status,user,ts) VALUES (?,?,?,?)", (cid, "lead", user["username"], ts))
        else:
            old = db.q1("SELECT * FROM clients WHERE id=?", (cid,))
            for k, v in data.items():
                if old[k] != v:
                    c.execute(f"UPDATE clients SET {k}=?, updated_at=? WHERE id=?", (v, ts, cid))
                    if k != "name_key":
                        db.log(user["username"], "client", cid, "update", client_id=cid, field=k, old=old[k], new=v)
        if contact is not None:
            contact = {k: (contact.get(k) or "").strip() or None for k in ("name", "position", "email", "mobile")}
            _check_contact(contact)
            old = db.q1("SELECT * FROM client_contacts WHERE client_id=? AND is_primary=1", (cid,))
            if contact["name"]:
                if old:
                    c.execute("UPDATE client_contacts SET name=?,position=?,email=?,mobile=? WHERE id=?", (*contact.values(), old["id"]))
                else:
                    c.execute("INSERT INTO client_contacts(client_id,name,position,email,mobile,is_primary) VALUES (?,?,?,?,?,1)", (cid, *contact.values()))
                before = {k: old[k] for k in contact} if old else None
                if before != contact:
                    db.log(user["username"], "contact", cid, "update", client_id=cid, old=before, new=contact)
            elif any(contact.values()):
                raise AppError(422, "Contact person name is required", "اسم جهة الاتصال مطلوب")
    return cid


def _check_contact(k: dict) -> None:
    if k["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", k["email"]):
        raise AppError(422, "Invalid email address", "البريد الإلكتروني غير صحيح")
    if k["mobile"] and not re.fullmatch(r"\+?[\d\s\-]{8,18}", k["mobile"]):
        raise AppError(422, "Invalid mobile number", "رقم الجوال غير صحيح")


def add_contact(user: dict, cid: int, contact: dict) -> None:
    contact = {k: (contact.get(k) or "").strip() or None for k in ("name", "position", "email", "mobile")}
    if not contact["name"]:
        raise AppError(422, "Contact person name is required", "اسم جهة الاتصال مطلوب")
    _check_contact(contact)
    with db.tx() as c:
        c.execute("INSERT INTO client_contacts(client_id,name,position,email,mobile) VALUES (?,?,?,?,?)", (cid, *contact.values()))
        db.log(user["username"], "contact", cid, "create", client_id=cid, new=contact)


def set_status(user: str, cid: int, new: str, note: str | None = None) -> None:
    with db.tx() as c:
        old = db.q1("SELECT status FROM clients WHERE id=?", (cid,))["status"]
        if old == new:
            return
        c.execute("UPDATE clients SET status=?, updated_at=? WHERE id=?", (new, db.now(), cid))
        c.execute("INSERT INTO client_status_history(client_id,old_status,new_status,note,user,ts) VALUES (?,?,?,?,?,?)",
                  (cid, old, new, note, user, db.now()))
        db.log(user, "client", cid, "status", client_id=cid, field="status", old=old, new=new, note=note)


def progress(user: str, cid: int, new: str) -> None:
    """Pipeline step caused by an action. Contracted clients keep their status while they are re-priced."""
    if db.q1("SELECT status FROM clients WHERE id=?", (cid,))["status"] not in CONTRACTED:
        set_status(user, cid, new)


def manual_move(user: dict, client: dict, new: str, note: str | None) -> None:
    if new not in cat.MANUAL_MOVES[client["status"]]:
        raise AppError(409, "This status change is not allowed here; it happens through the related action",
                       "هذا الانتقال غير متاح يدويًا؛ يتم من خلال الإجراء المرتبط به")
    cid = client["id"]
    with db.tx() as c:
        if new == "resume":
            new = db.q1("SELECT old_status FROM client_status_history WHERE client_id=? AND new_status='on_hold' ORDER BY id DESC LIMIT 1", (cid,))["old_status"]
        if new == "closed":
            if not (note or "").strip():
                raise AppError(422, "A reason is required to close the client", "سبب الإغلاق مطلوب")
            c.execute("UPDATE contracts SET status='ended' WHERE client_id=? AND status='signed'", (cid,))
        set_status(user["username"], cid, new, note)


def delete_client(user: dict, cid: int) -> None:
    with db.tx() as c:
        if db.q1("SELECT 1 FROM contracts WHERE client_id=? AND status='signed'", (cid,)):
            raise AppError(409, "This client has a signed contract. Close the client first.", "لدى العميل عقد ساري. أغلق ملف العميل أولًا.")
        c.execute("UPDATE clients SET deleted_at=? WHERE id=?", (db.now(), cid))
        c.execute("UPDATE questionnaire_links SET revoked_at=? WHERE client_id=? AND revoked_at IS NULL", (db.now(), cid))
        db.log(user["username"], "client", cid, "delete", client_id=cid)


# --------------------------------------------------------------------------------- questionnaire
def answers(cid: int) -> dict:
    return {r["question"]: db.load(r["value"]) for r in db.q("SELECT question,value FROM kyc_responses WHERE client_id=?", (cid,))}


def save_answers(actor: str, cid: int, values: dict) -> None:
    clean = {k: qn.clean(k, v) for k, v in values.items()}
    with db.tx() as c:
        old = answers(cid)
        for k, v in clean.items():
            if old.get(k) == v and type(old.get(k)) is type(v):
                continue
            if v is None:
                c.execute("DELETE FROM kyc_responses WHERE client_id=? AND question=?", (cid, k))
            else:
                c.execute("INSERT INTO kyc_responses VALUES (?,?,?,?,?) ON CONFLICT(client_id,question) DO UPDATE SET "
                          "value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at", (cid, k, db.dump(v), actor, db.now()))
            db.log(actor, "kyc", cid, "answer", client_id=cid, field=k, old=old.get(k), new=v)


def banks(cid: int) -> list[dict]:
    return db.q("SELECT bank_name,account_masked,currency,incoming,outgoing FROM bank_accounts WHERE client_id=? ORDER BY id", (cid,))


def save_banks(actor: str, cid: int, rows: list[dict]) -> None:
    out = []
    for r in rows:
        digits = re.sub(r"\W", "", r.get("account_masked") or "")
        out.append({"bank_name": r["bank_name"].strip(), "account_masked": f"****{digits[-4:]}" if digits else None,   # only the last 4 characters are ever stored
                    "currency": r["currency"].strip().upper(), "incoming": r.get("incoming"), "outgoing": r.get("outgoing")})
    if any(not r["bank_name"] or not re.fullmatch(r"[A-Z]{3}", r["currency"]) for r in out):
        raise AppError(422, "Each bank account needs a bank name and a 3-letter currency", "كل حساب يحتاج إلى اسم البنك ورمز عملة من 3 أحرف")
    keys = [(r["bank_name"].casefold(), r["account_masked"]) for r in out if r["account_masked"]]
    if len(keys) != len(set(keys)):
        raise AppError(422, "The same bank account is entered twice", "نفس الحساب البنكي مدخل مرتين")
    with db.tx() as c:
        old = banks(cid)
        if old == out:
            return
        c.execute("DELETE FROM bank_accounts WHERE client_id=?", (cid,))
        c.executemany("INSERT INTO bank_accounts(client_id,bank_name,account_masked,currency,incoming,outgoing) VALUES (?,?,?,?,?,?)",
                      [(cid, *r.values()) for r in out])
        db.log(actor, "bank_accounts", cid, "update", client_id=cid, old=old, new=out)


def services(cid: int) -> dict:
    return {r["service_code"]: {"required": bool(r["required"]), "frequency": r["frequency"], "responsibility": r["responsibility"],
                                "extra_work": r["extra_work"]}
            for r in db.q("SELECT cs.* FROM client_services cs JOIN services s ON s.code=cs.service_code WHERE client_id=? ORDER BY s.sort", (cid,))}


def save_services(user: dict, cid: int, rows: dict) -> None:
    kinds = {r["code"]: r["category"] for r in db.q("SELECT code,category FROM services")}
    with db.tx() as c:
        old = services(cid)
        for code, r in rows.items():
            f = r["frequency"]
            if code not in kinds or f not in cat.FREQ_LABELS or (f == "one_time") != (kinds[code] == "one_time") \
                    or (r.get("responsibility") or "full") not in cat.RESPONSIBILITY:
                raise AppError(422, f"Invalid service selection: {code}", f"اختيار خدمة غير صحيح: {code}")
            new = {"required": bool(r["required"]), "frequency": f, "responsibility": r.get("responsibility") or None,
                   "extra_work": (r.get("extra_work") or "").strip() or None}
            if old.get(code) == new or (code not in old and not new["required"]):
                continue
            c.execute("INSERT INTO client_services VALUES (?,?,?,?,?,?) ON CONFLICT(client_id,service_code) DO UPDATE SET required=excluded.required, "
                      "frequency=excluded.frequency, responsibility=excluded.responsibility, extra_work=excluded.extra_work", (cid, code, *new.values()))
            db.log(user["username"], "client_service", code, "update", client_id=cid, field=code, old=old.get(code), new=new)


def create_link(user: dict, cid: int) -> dict:
    token = secrets.token_urlsafe(32)
    exp = (datetime.now(timezone.utc) + timedelta(days=config.LINK_DAYS)).isoformat(timespec="seconds")
    with db.tx() as c:
        c.execute("UPDATE questionnaire_links SET revoked_at=? WHERE client_id=? AND revoked_at IS NULL", (db.now(), cid))
        lid = c.execute("INSERT INTO questionnaire_links(client_id,token_hash,created_by,created_at,expires_at) VALUES (?,?,?,?,?)",
                        (cid, hashlib.sha256(token.encode()).hexdigest(), user["username"], db.now(), exp)).lastrowid
        db.log(user["username"], "questionnaire_link", lid, "create", client_id=cid)
        if db.q1("SELECT status FROM clients WHERE id=?", (cid,))["status"] == "lead":
            set_status(user["username"], cid, "questionnaire_sent")
    return {"token": token, "expires_at": exp}


def link_client(token: str | None) -> dict:
    r = db.q1("SELECT l.*, c.name FROM questionnaire_links l JOIN clients c ON c.id=l.client_id WHERE l.token_hash=? AND l.revoked_at IS NULL "
              "AND c.deleted_at IS NULL", (hashlib.sha256((token or "").encode()).hexdigest(),))
    if not r or r["expires_at"] < datetime.now(timezone.utc).isoformat():
        raise AppError(404, "This link is not valid or has expired. Please ask us for a new one.", "الرابط غير صالح أو انتهت صلاحيته. يرجى طلب رابط جديد.")
    if r["submitted_at"]:
        raise AppError(410, "The questionnaire was already submitted. Thank you.", "تم إرسال الاستبيان من قبل. شكرًا لكم.")
    return r


# ----------------------------------------------------------------------------------- assessments
def snapshot(cid: int) -> dict:
    """Everything the engines read. Answers to follow-up questions that no longer apply are left out."""
    cl = db.q1("SELECT cr_number,activity_id,legal_type,fiscal_year_end,branches,annual_revenue FROM clients WHERE id=?", (cid,))
    ct = db.q1("SELECT name FROM client_contacts WHERE client_id=? AND is_primary=1", (cid,))
    a = answers(cid)
    keep = {k: v for k, v in a.items() if k in qn.PEAK_IDS or qn.applicable(qn.BY_ID[k], a)}
    docs = {}
    for r in db.q("SELECT doc_type,stored_path FROM documents WHERE client_id=? AND deleted_at IS NULL", (cid,)):
        if r["stored_path"] or r["doc_type"] not in docs:
            docs[r["doc_type"]] = "uploaded" if r["stored_path"] else "waived"
    return {"client": {**cl, "contact": ct["name"] if ct else None}, "answers": dict(sorted(keep.items())), "banks": banks(cid),
            "services": services(cid), "documents": docs}


def is_stale(a: dict) -> bool:
    """True when questionnaire data that feeds the price has changed since the assessment. New documents alone do not count."""
    pick = lambda i: {k: i[k] for k in ("answers", "banks", "services")} | {"b": i["client"]["branches"]}
    return pick(db.load(a["inputs"])) != pick(snapshot(a["client_id"]))


def get_assessment(aid: int) -> dict:
    a = db.q1("SELECT * FROM assessments WHERE id=?", (aid,))
    if not a:
        raise not_found()
    return a


def latest_assessment(cid: int) -> dict | None:
    return db.q1("SELECT * FROM assessments WHERE client_id=? ORDER BY version DESC LIMIT 1", (cid,))


def _overrides(aid: int) -> dict:
    return {r["driver"]: r for r in db.q("SELECT driver,override,override_reason,override_by FROM transaction_volumes WHERE assessment_id=? AND override IS NOT NULL", (aid,))}


def _store(aid: int, inputs: dict) -> dict:
    """Evaluate and save the result, its volumes and its workload rows."""
    a = get_assessment(aid)
    res = workload.evaluate(inputs, pricing.config(), _overrides(aid), a["adjust_hours"])
    with db.tx() as c:
        c.execute("UPDATE assessments SET inputs=?,result=?,level=?,score=?,hours=?,completeness=?,confidence=? WHERE id=?",
                  (db.dump(inputs), db.dump(res), res["complexity"]["level"], res["complexity"]["score"],
                   res["hours"]["monthly"] if res["hours"]["complete"] else None, res["completeness"], res["confidence"], aid))
        for d, v in res["volumes"].items():
            c.execute("INSERT INTO transaction_volumes(assessment_id,driver,volume,note_en,note_ar) VALUES (?,?,?,?,?) "
                      "ON CONFLICT(assessment_id,driver) DO UPDATE SET volume=excluded.volume,note_en=excluded.note_en,note_ar=excluded.note_ar",
                      (aid, d, v.get("questionnaire_volume", v["volume"]), v["note_en"], v["note_ar"]))
        c.execute("DELETE FROM estimated_workload WHERE assessment_id=?", (aid,))
        c.executemany("INSERT INTO estimated_workload(assessment_id,kind,code,volume,minutes_per_unit,hours) VALUES (?,?,?,?,?,?)",
                      [(aid, r["kind"], r["code"], r["volume"], r["standard"], r["hours"]) for r in res["hours"]["rows"]])
    return res


def run_assessment(user: dict, cid: int) -> int:
    """Refresh the open preliminary assessment, or start the next version."""
    with db.tx() as c:
        a = latest_assessment(cid)
        if a and a["status"] == "preliminary":
            aid = a["id"]
        else:
            aid = c.execute("INSERT INTO assessments(client_id,version,status,inputs,result,created_by,created_at) VALUES (?,?,'preliminary','{}','{}',?,?)",
                            (cid, a["version"] + 1 if a else 1, user["username"], db.now())).lastrowid
        _store(aid, snapshot(cid))
        db.log(user["username"], "assessment", aid, "run", client_id=cid)
        return aid


def complete_questionnaire(user: dict, cid: int) -> None:
    inp = snapshot(cid)
    if not workload.required(inp):
        raise AppError(409, "Select the required services first", "حدد الخدمات المطلوبة أولًا")
    miss = [m for m in workload.missing_inputs(inp)[0] if m["critical"]]
    if miss:
        raise AppError(409, f"{len(miss)} essential answers are missing", f"توجد {len(miss)} إجابات جوهرية ناقصة", items=miss)
    with db.tx():
        db.log(user["username"], "kyc", cid, "complete", client_id=cid)
        progress(user["username"], cid, "questionnaire_completed")


def _latest_only(a: dict, *statuses: str) -> None:
    if a["id"] != latest_assessment(a["client_id"])["id"]:
        raise AppError(409, "A newer assessment exists", "يوجد تقييم أحدث")
    if a["status"] not in statuses:
        raise AppError(409, "This action is not available at the current assessment status", "الإجراء غير متاح في حالة التقييم الحالية")


def complete_assessment(user: dict, aid: int) -> None:
    with db.tx() as c:
        a = get_assessment(aid)
        _latest_only(a, "preliminary")
        res = _store(aid, snapshot(a["client_id"]))
        bl = workload.blockers(res)
        if bl:
            raise AppError(409, "The client is not ready for the final assessment", "العميل غير جاهز للتقييم النهائي", items=bl)
        c.execute("UPDATE assessments SET status='completed',completed_by=?,completed_at=? WHERE id=?", (user["username"], db.now(), aid))
        db.log(user["username"], "assessment", aid, "complete", client_id=a["client_id"])
        progress(user["username"], a["client_id"], "assessment_completed")


def review_assessment(user: dict, aid: int, approve: bool, note: str | None) -> None:
    note = (note or "").strip() or None
    with db.tx() as c:
        a = get_assessment(aid)
        _latest_only(a, "completed")
        if approve:
            if is_stale(a):
                raise AppError(409, "Client data changed after this assessment. Return it and run it again.", "تغيرت بيانات العميل بعد التقييم. أعده ثم شغّل التقييم من جديد.")
            if db.load(a["result"])["alerts"] and not note:
                raise AppError(422, "There are open alerts: a review note is required", "توجد ملاحظات مفتوحة: ملاحظة المراجع مطلوبة")
            c.execute("UPDATE assessments SET status='reviewed',reviewed_by=?,reviewed_at=?,review_note=? WHERE id=?", (user["username"], db.now(), note, aid))
        else:
            if not note:
                raise AppError(422, "A reason is required to return the assessment", "سبب الإعادة مطلوب")
            c.execute("UPDATE assessments SET status='preliminary',review_note=?,completed_by=NULL,completed_at=NULL WHERE id=?", (note, aid))
        db.log(user["username"], "assessment", aid, "review" if approve else "return", client_id=a["client_id"], note=note)


def override_volume(user: dict, aid: int, driver: str, volume, reason: str | None) -> None:
    if driver not in cat.DRIVERS:
        raise not_found()
    v = dec(volume, "volume", "حجم العمل")
    reason = (reason or "").strip() or None
    if v is not None and not reason:
        raise AppError(422, "A reason is required", "السبب مطلوب")
    with db.tx() as c:
        a = get_assessment(aid)
        _latest_only(a, "preliminary", "completed")
        old = db.q1("SELECT override FROM transaction_volumes WHERE assessment_id=? AND driver=?", (aid, driver))
        c.execute("UPDATE transaction_volumes SET override=?,override_reason=?,override_by=? WHERE assessment_id=? AND driver=?",
                  (v, reason, user["username"] if v is not None else None, aid, driver))
        db.log(user["username"], "assessment", aid, "override_volume", client_id=a["client_id"], field=driver, old=old["override"], new=v, note=reason)
        _store(aid, db.load(a["inputs"]))


def adjust_hours(user: dict, aid: int, value, reason: str | None) -> None:
    h = dec(value, "hours", "الساعات", hi=D(10_000))
    reason = (reason or "").strip() or None
    if h is not None and not reason:
        raise AppError(422, "A reason is required", "السبب مطلوب")
    with db.tx() as c:
        a = get_assessment(aid)
        _latest_only(a, "preliminary", "completed")
        c.execute("UPDATE assessments SET adjust_hours=?,adjust_reason=? WHERE id=?", (h, reason, aid))
        db.log(user["username"], "assessment", aid, "adjust_hours", client_id=a["client_id"], field="hours", old=a["adjust_hours"], new=h, note=reason)
        _store(aid, db.load(a["inputs"]))


# --------------------------------------------------------------------------------------- pricing
def price(a: dict, discount: str | None = None, cfg: dict | None = None) -> dict:
    res, cfg = db.load(a["result"]), cfg or pricing.config()
    sv = workload.required(db.load(a["inputs"]))
    return pricing.compute(res["volumes"], sv, a["level"], cfg, discount, a["adjust_hours"])


def not_quotable(a: dict | None, cfg: dict) -> list[dict]:
    if not a:
        return [{"en": "No assessment yet", "ar": "لا يوجد تقييم بعد"}]
    out = []
    if a["status"] != "reviewed":
        out.append({"en": "The assessment has not been reviewed", "ar": "لم تتم مراجعة التقييم"})
    if is_stale(a):
        out.append({"en": "Client data changed after the assessment; run it again", "ar": "تغيرت بيانات العميل بعد التقييم؛ يلزم إعادة التقييم"})
    res = db.load(a["result"])
    if workload.complexity(db.load(a["inputs"]), res["volumes"], cfg)["level"] != a["level"]:
        out.append({"en": "The complexity rules changed after the assessment; run it again", "ar": "تغيرت قواعد التعقيد بعد التقييم؛ يلزم إعادة التقييم"})
    return out


def _discount(value, cfg: dict) -> str:
    v = dec(value, "discount", "الخصم", hi=D(100))
    v = v if v is not None else cfg["settings"]["default_discount_pct"] or "0"
    cap = cfg["settings"]["max_discount_pct"]
    if D(v) > 0 and cap is None and value not in (None, ""):
        raise AppError(422, "Set the maximum discount in the pricing configuration first", "حدد الحد الأعلى للخصم في إعدادات التسعير أولًا")
    if cap is not None and D(v) > D(cap):
        raise AppError(422, f"Discount is above the approved maximum ({cap}%)", f"الخصم يتجاوز الحد الأعلى المعتمد ({cap}٪)")
    return v


# ------------------------------------------------------------------------------------ quotations
def get_quote(qid: int) -> dict:
    r = db.q1("SELECT * FROM quotations WHERE id=?", (qid,))
    if not r:
        raise not_found()
    return r


def create_quote(user: dict, cid: int, body: dict) -> int:
    with db.tx() as c:
        cfg = pricing.config()
        st, a = cfg["settings"], latest_assessment(cid)
        disc = _discount(body.get("discount_pct"), cfg)
        problems = not_quotable(a, cfg)
        p = price(a, disc, cfg) if a else None
        problems += p["missing"] if p else []
        lang = body["language"]
        for k, (_, en, ar, group, needed) in cat.SETTINGS.items():
            other = {"ar": "_en", "en": "_ar"}.get(lang)
            if needed and group in ("quote", "company") and st[k] is None and not (other and k.endswith(other)):
                problems.append({"en": en, "ar": ar})
        if db.q1(f"SELECT 1 FROM quotations WHERE client_id=? AND status IN {OPEN_QUOTES}", (cid,)):
            problems.append({"en": "The client already has an open quote; withdraw it first", "ar": "لدى العميل عرض سعر مفتوح؛ اسحبه أولًا"})
        if problems:
            raise AppError(409, "A quote cannot be issued yet", "لا يمكن إصدار عرض السعر بعد", items=problems)
        today = date.today()
        t = p["totals"]
        contract_total = D(t["monthly_total"]) * body["contract_months"] + D(t["one_time_total"])
        prefix = f"Q-{today.year}-"
        last = db.q1("SELECT MAX(CAST(substr(reference,?) AS INTEGER)) n FROM quotations WHERE reference LIKE ?", (len(prefix) + 1, prefix + "%"))["n"]
        sv = services(cid)
        cl = db.q1("SELECT c.name,c.cr_number,c.vat_number,c.address,b.name_en,b.name_ar FROM clients c LEFT JOIN business_activities b ON b.id=c.activity_id WHERE c.id=?", (cid,))
        res = db.load(a["result"])
        snap = {"pricing": p, "client": cl, "company": {k: v for k, v in st.items() if k.startswith("company_") or k == "logo_path"},
                "texts": {k: st[k] for k in ("exclusions_ar", "exclusions_en", "assumptions_ar", "assumptions_en")},
                "scope": {k: v for k, v in sv.items() if v["required"]},
                "volumes": {d: v["volume"] for d, v in res["volumes"].items() if res["scope"][d] and v["volume"] not in (None, "0")}}
        row = {"reference": f"{prefix}{(last or 0) + 1:04d}", "client_id": cid, "assessment_id": a["id"], "status": "draft",
               "quote_date": today.isoformat(), "valid_until": (today + timedelta(days=int(st["validity_days"]))).isoformat(),
               "contract_months": body["contract_months"], "language": lang, "payment_terms_en": st["payment_terms_en"],
               "payment_terms_ar": st["payment_terms_ar"], "notes_en": body.get("notes_en"), "notes_ar": body.get("notes_ar"),
               "discount_pct": disc, "snapshot": db.dump(snap), "monthly_fee": t["monthly_net"], "monthly_total": t["monthly_total"],
               "one_time_total": t["one_time_total"], "contract_total": str(contract_total), "created_by": user["username"], "created_at": db.now()}
        qid = c.execute(f"INSERT INTO quotations({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values())).lastrowid
        c.executemany("INSERT INTO quotation_items(quotation_id,sort,section,code,name_en,name_ar,volume,unit_size,unit_rate,amount,explain_en,explain_ar) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(qid, i, x["section"], x["code"], x["name_en"], x["name_ar"], x["volume"], x["unit_size"], x["unit_rate"], x["amount"],
                        x["explain_en"], x["explain_ar"]) for i, x in enumerate(p["lines"])])
        db.log(user["username"], "quotation", qid, "create", client_id=cid, new={"reference": row["reference"], "contract_total": row["contract_total"]})
        return qid


def _move_quote(user: dict, q: dict, allowed: tuple, new: str, note: str | None = None, **cols) -> None:
    if q["status"] not in allowed:
        raise AppError(409, "This action is not available at the current quote status", "الإجراء غير متاح في حالة العرض الحالية")
    cols["status"] = new
    with db.tx() as c:
        c.execute(f"UPDATE quotations SET {','.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), q["id"]))
        db.log(user["username"], "quotation", q["id"], new, client_id=q["client_id"], field="status", old=q["status"], new=new, note=note)


def _still_current(q: dict) -> None:
    """The draft must still match the client's data and the approved prices."""
    cfg, a = pricing.config(), latest_assessment(q["client_id"])
    bad = not_quotable(a, cfg)
    if a["id"] != q["assessment_id"] or bad:
        raise AppError(409, "The assessment behind this quote has changed. Withdraw it and create a new one.", "تغير التقييم الذي بُني عليه العرض. اسحبه وأنشئ عرضًا جديدًا.", items=bad)
    p = price(a, q["discount_pct"], cfg)
    old = db.load(q["snapshot"])["pricing"]
    if (p["totals"], p["lines"]) != (old["totals"], old["lines"]):
        raise AppError(409, "Prices changed after this quote was prepared. Withdraw it and create a new one.", "تغيرت الأسعار بعد إعداد العرض. اسحبه وأنشئ عرضًا جديدًا.")


def review_items(user: dict, qid: int, ids: list[int], ok: bool) -> None:
    with db.tx() as c:
        q = get_quote(qid)
        if q["status"] != "draft":
            raise AppError(409, "Only draft quotes can be reviewed", "المراجعة متاحة لعروض المسودة فقط")
        for i in ids:
            c.execute("UPDATE quotation_items SET reviewed_by=?,reviewed_at=? WHERE id=? AND quotation_id=?",
                      (user["username"] if ok else None, db.now() if ok else None, i, qid))
        db.log(user["username"], "quotation", qid, "review_lines" if ok else "unreview_lines", client_id=q["client_id"], new=ids)


def submit_quote(user: dict, qid: int) -> None:
    with db.tx():
        q = get_quote(qid)
        if db.q1("SELECT 1 FROM quotation_items WHERE quotation_id=? AND reviewed_by IS NULL", (qid,)):
            raise AppError(409, "Every price line must be reviewed first", "يجب مراجعة جميع بنود السعر أولًا")
        if q["status"] == "draft":
            _still_current(q)
        _move_quote(user, q, ("draft",), "pending_approval", submitted_by=user["username"], submitted_at=db.now())
        progress(user["username"], q["client_id"], "quote_pending")


def approve_quote(user: dict, qid: int, approve: bool, note: str | None) -> None:
    with db.tx() as c:
        q = get_quote(qid)
        if q["status"] != "pending_approval":
            raise AppError(409, "This quote is not waiting for approval", "العرض ليس بانتظار الاعتماد")
        if user["username"] in (q["created_by"], q["submitted_by"]):
            raise AppError(403, "A quote cannot be approved by the person who prepared or submitted it", "لا يجوز اعتماد العرض ممن أعدّه أو قدّمه")
        if approve:
            _still_current(q)
            _move_quote(user, q, ("pending_approval",), "approved", note, approved_by=user["username"], approved_at=db.now())
        else:
            if not (note or "").strip():
                raise AppError(422, "A reason is required", "السبب مطلوب")
            _move_quote(user, q, ("pending_approval",), "draft", note, decision_note=note, submitted_by=None, submitted_at=None)
            c.execute("UPDATE quotation_items SET reviewed_by=NULL,reviewed_at=NULL WHERE quotation_id=?", (qid,))


def _check_validity(q: dict) -> None:
    if q["valid_until"] < date.today().isoformat():
        raise AppError(409, "The offer validity has passed. Issue a new quote.", "انتهت مدة سريان العرض. أصدر عرضًا جديدًا.")


def send_quote(user: dict, qid: int) -> None:
    with db.tx():
        q = get_quote(qid)
        _check_validity(q)
        _move_quote(user, q, ("approved",), "sent", sent_at=db.now())
        for o in db.q("SELECT * FROM quotations WHERE client_id=? AND status='sent' AND id<>?", (q["client_id"], qid)):
            _move_quote(user, o, ("sent",), "superseded", f"Replaced by {q['reference']}")
        progress(user["username"], q["client_id"], "quote_sent")


def withdraw_quote(user: dict, qid: int, note: str | None) -> None:
    with db.tx():
        q = get_quote(qid)
        _move_quote(user, q, OPEN_QUOTES, "superseded", note, decision_note=note)
        if q["status"] != "draft":
            sent = db.q1("SELECT 1 FROM quotations WHERE client_id=? AND status='sent'", (q["client_id"],))
            progress(user["username"], q["client_id"], "negotiation" if sent else "assessment_completed")


def decide_quote(user: dict, qid: int, accepted: bool, start: date | None, note: str | None) -> None:
    with db.tx() as c:
        q = get_quote(qid)
        note = (note or "").strip() or None
        if not accepted:
            if not note:
                raise AppError(422, "A reason is required", "السبب مطلوب")
            _move_quote(user, q, ("sent",), "rejected", note, decided_at=db.now(), decision_note=note)
            progress(user["username"], q["client_id"], "negotiation")
            return
        _check_validity(q)
        if start is None:
            raise AppError(422, "Contract start date is required", "تاريخ بداية العقد مطلوب")
        _move_quote(user, q, ("sent",), "accepted", note, decided_at=db.now(), decision_note=note)
        c.execute("UPDATE contracts SET status='replaced' WHERE client_id=? AND status='signed'", (q["client_id"],))
        c.execute("INSERT INTO contracts(client_id,quotation_id,agreed_monthly_fee,signed_on,start_date,months,status,created_by,created_at) VALUES (?,?,?,?,?,?,'signed',?,?)",
                  (q["client_id"], qid, q["monthly_fee"], date.today().isoformat(), start.isoformat(), q["contract_months"], user["username"], db.now()))
        db.log(user["username"], "contract", qid, "create", client_id=q["client_id"], new={"monthly_fee": q["monthly_fee"], "start": start.isoformat()})
        progress(user["username"], q["client_id"], "contract_signed")


# ------------------------------------------------------------------------------------- dashboard
def dashboard(user: dict, cond: str, args: list) -> dict:
    fees, hrs = "view_quotes" in user["perms"], bool({"assess", "view_pricing"} & user["perms"])
    cl = db.q(f"SELECT c.id,c.name,c.status,b.name_en activity_en,b.name_ar activity_ar FROM clients c LEFT JOIN business_activities b ON b.id=c.activity_id WHERE {cond} ORDER BY c.name", args)
    ids = {c["id"] for c in cl}
    latest = {a["client_id"]: a for a in db.q("SELECT id,client_id,status,level,hours,result FROM assessments ORDER BY version") if a["client_id"] in ids}
    quotes = [q for q in db.q("SELECT client_id,status,monthly_fee,approved_at FROM quotations ORDER BY id") if q["client_id"] in ids]
    contracts = {k["client_id"]: k for k in db.q("SELECT client_id,agreed_monthly_fee FROM contracts WHERE status='signed'")}
    started = {r["client_id"] for r in db.q("SELECT DISTINCT client_id FROM kyc_responses")}
    active = [c for c in cl if c["status"] == "active"]
    mrr = sum((D(contracts[c["id"]]["agreed_monthly_fee"]) for c in active if c["id"] in contracts), D(0))
    n_fee = sum(c["id"] in contracts for c in active)
    act_hours = [latest[c["id"]]["hours"] for c in active if c["id"] in latest]
    known = [D(h) for h in act_hours if h is not None]
    k = {"clients": len(cl), "prospects": sum(c["status"] == "lead" for c in cl),
         "pending_kyc": sum(c["status"] == "questionnaire_sent" or (c["status"] == "lead" and c["id"] in started) for c in cl),
         "assessed": sum(a["status"] != "preliminary" for a in latest.values()), "active": len(active)}
    if fees:
        k |= {"quotes_issued": sum(q["approved_at"] is not None for q in quotes), "quotes_pending": sum(q["status"] == "pending_approval" for q in quotes),
              "mrr": str(mrr), "avg_fee": str(workload.r2(mrr / n_fee)) if n_fee else None}
    if hrs:
        k |= {"hours": workload.s(sum(known, D(0))), "hours_unknown": len(active) - len(known)}
    count = {}
    for c in cl:
        key = (c["activity_en"] or "Not stated", c["activity_ar"] or "غير محدد")
        count[key] = count.get(key, 0) + 1
    cuts = sorted(r["min_value"] for r in db.q("SELECT min_value FROM complexity_factors WHERE metric='transactions'"))
    edges = [0, *cuts]
    bands = {i: 0 for i in range(len(edges))}
    unknown = 0
    for c in cl:
        res = db.load(latest[c["id"]]["result"]) if c["id"] in latest else None
        row = next((r for r in res["complexity"]["rows"] if r["metric"] == "transactions"), None) if res else None
        if row is None or any(u["metric"] == "transactions" for u in res["complexity"]["unknown"]):
            unknown += 1
        else:
            bands[max(i for i, e in enumerate(edges) if D(row["value"]) >= e)] += 1
    label = lambda i: f"{edges[i]}–{edges[i + 1] - 1}" if i + 1 < len(edges) else f"{edges[i]}+"
    lv = {x: sum(a["level"] == x and a["status"] != "preliminary" for a in latest.values()) for x in cat.LEVELS}
    out = {"kpis": k, "by_activity": [{"en": e, "ar": a, "n": n} for (e, a), n in sorted(count.items(), key=lambda x: -x[1])],
           "by_volume": [{"en": label(i), "ar": label(i), "n": n} for i, n in bands.items()], "volume_unknown": unknown,
           "by_level": [{"level": x, "en": cat.LEVELS[x][0], "ar": cat.LEVELS[x][1], "n": n} for x, n in lv.items()],
           "status": [{"status": x, "en": cat.STATUSES[x][0], "ar": cat.STATUSES[x][1], "n": sum(c["status"] == x for c in cl)} for x in cat.STATUSES]}
    if fees:
        sent = {q["client_id"] for q in quotes if q["status"] in ("sent", "accepted", "rejected")}
        out["revenue"] = sorted(({"id": c["id"], "name": c["name"], "fee": contracts[c["id"]]["agreed_monthly_fee"]} for c in active if c["id"] in contracts),
                                key=lambda r: -D(r["fee"]))
        out["unquoted"] = [{"id": c["id"], "name": c["name"], "status": c["status"]} for c in cl if c["id"] not in sent and c["status"] not in (*CONTRACTED, "closed")]
    if fees and "view_pricing" in user["perms"]:
        pts = {}
        for q in db.q("SELECT q.client_id,q.monthly_fee,q.snapshot FROM quotations q WHERE q.status IN ('approved','sent','accepted') ORDER BY q.id"):
            h = db.load(q["snapshot"])["pricing"]["hours"]
            if q["client_id"] in ids and h["complete"]:
                pts[q["client_id"]] = {"id": q["client_id"], "hours": h["monthly"], "fee": q["monthly_fee"]}
        names = {c["id"]: c["name"] for c in cl}
        out["fee_hours"] = [{**p, "name": names[i]} for i, p in pts.items()]
    return out
