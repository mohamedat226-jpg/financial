"""Wording of stored codes (audit trail, field names) in English and Arabic. The stored record itself is never changed."""
from __future__ import annotations

import json

from . import catalog as cat, db, questionnaire as qn, security

ENTITIES = {
    "bank_accounts": ("Bank accounts", "الحسابات البنكية"), "kyc": ("Questionnaire", "الاستبيان"), "user": ("User", "المستخدم"), "client": ("Client", "العميل"),
    "activity": ("Communication", "التواصل"), "assessment": ("Assessment", "التقييم"), "business_activity": ("Business activity", "النشاط الاقتصادي"),
    "client_service": ("Requested service", "الخدمة المطلوبة"), "complexity": ("Complexity rules", "قواعد التعقيد"), "contact": ("Contact", "جهة الاتصال"),
    "contract": ("Contract", "العقد"), "document": ("Document", "المستند"), "permission": ("Permission", "الصلاحية"), "pricing_config": ("Pricing setting", "إعداد التسعير"),
    "pricing_tiers": ("Volume tiers", "شرائح الحجم"), "questionnaire_link": ("Client link", "رابط العميل"), "quotation": ("Quote", "عرض السعر"), "service": ("Service fee", "أتعاب الخدمة"),
}
ACTIONS = {
    "update": ("changed", "تعديل"), "answer": ("answer changed", "تعديل إجابة"), "create": ("created", "إنشاء"), "submit": ("submitted", "إرسال"),
    "status": ("status changed", "تغيير الحالة"), "adjust_hours": ("hours added", "إضافة ساعات"), "complete": ("completed", "إكمال"),
    "override_volume": ("volume adjusted", "تعديل الحجم"), "review": ("approved", "اعتماد"), "return": ("returned", "إعادة"), "run": ("run", "تشغيل"),
    "active": ("activation changed", "تغيير التفعيل"), "delete": ("deleted", "حذف"), "approve": ("approved", "اعتماد"), "download": ("opened", "فتح"),
    "upload": ("uploaded", "رفع"), "waive": ("waived", "استثناء"), "revoke": ("cancelled", "إلغاء"), "review_lines": ("lines reviewed", "مراجعة البنود"),
    "unreview_lines": ("line review removed", "إلغاء مراجعة البنود"), "password_reset": ("password reset", "إعادة تعيين كلمة المرور"), "role": ("role changed", "تغيير الدور"),
    "password": ("password changed", "تغيير كلمة المرور"), "login": ("signed in", "تسجيل دخول"), "name": ("name changed", "تعديل الاسم"),
}
ROLES = {"admin": ("Admin", "مدير النظام"), "manager": ("Accounting manager", "مدير الحسابات"), "accountant": ("Accountant", "محاسب"), "sales": ("Sales", "المبيعات")}
FIELDS = {
    "name": ("Name", "الاسم"), "cr_number": ("Commercial registration", "رقم السجل التجاري"), "vat_number": ("VAT number", "الرقم الضريبي"),
    "incorporation_date": ("Date of incorporation", "تاريخ التأسيس"), "legal_type": ("Legal entity type", "نوع المنشأة"), "activity_id": ("Business activity", "النشاط الاقتصادي"),
    "activity_detail": ("Activity details", "تفاصيل النشاط"), "website": ("Website", "الموقع الإلكتروني"), "address": ("Address", "العنوان"),
    "fiscal_year_end": ("Financial year-end", "نهاية السنة المالية"), "branches": ("Number of branches", "عدد الفروع"), "locations": ("Business locations", "عدد مواقع العمل"),
    "annual_revenue": ("Annual revenue", "الإيرادات السنوية"), "assigned_to": ("Assigned to", "المسؤول"), "status": ("Status", "الحالة"), "contact": ("Contact", "جهة الاتصال"),
    "position": ("Job title", "المسمى الوظيفي"), "email": ("Email", "البريد الإلكتروني"), "mobile": ("Mobile", "الجوال"), "username": ("Username", "اسم المستخدم"),
    "full_name": ("Name", "الاسم"), "password": ("Password", "كلمة المرور"), "role": ("Role", "الدور"), "active": ("Active", "نشط"), "type": ("Type", "النوع"), "kind": ("Type", "النوع"),
    "text": ("Text", "النص"), "body": ("Text", "النص"), "ts": ("Date", "التاريخ"), "at": ("Date", "التاريخ"), "date": ("Date", "التاريخ"), "reference": ("Reference", "رقم العرض"),
    "contract_total": ("Contract value", "قيمة العقد"), "monthly_fee": ("Monthly fee", "الأتعاب الشهرية"), "start": ("Start date", "تاريخ البداية"), "start_date": ("Start date", "تاريخ البداية"),
    "bank_name": ("Bank", "البنك"), "account_masked": ("Last 4 digits", "آخر 4 أرقام"), "currency": ("Currency", "العملة"), "incoming": ("Incoming", "الوارد"), "outgoing": ("Outgoing", "الصادر"),
    "required": ("Required", "مطلوبة"), "frequency": ("Frequency", "الدورية"), "responsibility": ("Responsibility", "مستوى المسؤولية"), "extra_work": ("Additional work", "أعمال إضافية"),
    "fee": ("Fee each time", "الأتعاب عن كل مرة"), "fixed_hours": ("Fixed hours each time", "ساعات ثابتة عن كل مرة"), "method": ("Method", "الطريقة"), "unit_size": ("Rate per", "السعر لكل"),
    "minutes_per_unit": ("Minutes per unit", "دقائق لكل وحدة"), "tiers": ("Tiers", "الشرائح"), "from_qty": ("From", "من"), "to_qty": ("Up to", "حتى"), "rate": ("Rate", "السعر"),
    "factors": ("Factors", "العوامل"), "levels": ("Levels", "المستويات"), "metric": ("Factor", "العامل"), "min_value": ("From value", "من قيمة"), "points": ("Points", "النقاط"),
    "level": ("Level", "المستوى"), "min_score": ("From score", "من نقاط"), "price_multiplier": ("Price multiplier", "معامل السعر"), "hours_multiplier": ("Closing-hours multiplier", "معامل ساعات الإقفال"),
    "name_en": ("Name (English)", "الاسم بالإنجليزية"), "name_ar": ("Name (Arabic)", "الاسم بالعربية"), "logo_path": ("Logo", "الشعار"), "hours": ("Hours", "الساعات"),
    "contract_months": ("Contract months", "مدة العقد بالأشهر"), "discount_pct": ("Discount %", "نسبة الخصم ٪"), "language": ("Language", "اللغة"), "note": ("Note", "ملاحظة"), "reason": ("Reason", "السبب"),
    "volume": ("Volume", "الحجم"),
}
HIDDEN = {"name_key", "sha256"}            # internal values that mean nothing to a reader
_KINDS = {"note": ("Internal note", "ملاحظة داخلية"), "call": ("Phone call", "مكالمة"), "email": ("Email", "بريد إلكتروني"), "meeting": ("Meeting", "اجتماع"), "whatsapp": ("WhatsApp", "واتساب")}
_METHODS = {"graduated": ("Graduated", "تدريجي"), "volume": ("Whole volume", "كامل الحجم")}
_FIXED = {"status": cat.STATUSES | cat.QUOTE_STATUSES, "role": ROLES, "legal_type": cat.LEGAL_TYPES, "frequency": cat.FREQ_LABELS, "responsibility": cat.RESPONSIBILITY,
          "type": cat.DOC_TYPES, "kind": _KINDS, "method": _METHODS, "level": cat.LEVELS, "metric": cat.METRICS}


def field(key: str, i: int) -> str:
    if key in FIELDS:
        return FIELDS[key][i]
    if key in qn.BY_ID:
        return qn.BY_ID[key][("en", "ar")[i]]
    if key in qn.PEAK_IDS:
        return qn.peak_label(key)[i]
    for d, at in ((cat.SETTINGS, 1), (cat.SERVICE_NAMES, 0), (cat.DRIVERS, 0), (security.PERMISSIONS, 1)):
        if key in d:
            return d[key][at + i]
    return key


def person(username: str, i: int) -> str:
    if username == "system":
        return ("System", "النظام")[i]
    return ("Client link", "رابط العميل")[i] if username.startswith("client-link:") else username


def value(v, key: str | None, i: int, names: dict) -> str:
    """One stored value as text. `names` holds the labels of record numbers: {field: {id: (en, ar)}}."""
    if v is None:
        return "—"
    if isinstance(v, bool):
        return (("No", "لا"), ("Yes", "نعم"))[v][i]
    if isinstance(v, list):
        return ("; ", "؛ ")[i].join(value(x, key, i, names) for x in v) or "—"
    if isinstance(v, dict):
        return " · ".join(f"{field(k, i)}: {value(x, k, i, names)}" for k, x in v.items() if x is not None and k not in HIDDEN) or "—"
    if key in names and v in names[key]:
        return names[key][v][i]
    if key in _FIXED and v in _FIXED[key]:
        return _FIXED[key][v][i]
    if key in qn.BY_ID:
        return next((o[1 + i] for o in qn.BY_ID[key]["options"] if o[0] == v), str(v))
    return str(v)


def audit(rows: list[dict], lang: str) -> list[dict]:
    """Audit rows as a reader sees them. Codes stay in the database; only the wording is added here."""
    i = int(lang == "ar")
    names = {"assigned_to": {u["id"]: (u["full_name"],) * 2 if u["full_name"] != security.SYSTEM_ADMIN else ROLES["admin"] for u in db.q("SELECT id,full_name FROM users")},
             "activity_id": {a["id"]: (a["name_en"], a["name_ar"]) for a in db.q("SELECT id,name_en,name_ar FROM business_activities")}}
    out = []
    for r in rows:
        key = r["field"] or {"document": "type"}.get(r["entity"] if r["action"] == "waive" else "")
        vals = [value(json.loads(v) if v is not None else None, key, i, names) for v in (r["old_value"], r["new_value"])]
        what = ACTIONS.get(r["action"]) or cat.QUOTE_STATUSES.get(r["action"]) or (r["action"],) * 2
        # which record or field: the changed field, or the item whose code is the record number
        parts = [r["field"]] if r["field"] else []
        if r["entity"] in ("service", "pricing_tiers") or (r["entity"] == "permission"):
            parts.insert(0, r["entity_id"])
        about = " · ".join(dict.fromkeys(ROLES[p][i] if r["entity"] == "permission" and p in ROLES else field(p, i) for p in parts if p))
        out.append({"id": r["id"], "ts": r["ts"], "user": person(r["user"], i), "client": r["client"], "action": f"{ENTITIES.get(r['entity'], (r['entity'],) * 2)[i]}: {what[i].lower()}",
                    "field": about, "before": vals[0], "after": vals[1], "note": r["note"]})
    return out


def codes_matching(text: str) -> list[str]:
    """Stored codes whose English or Arabic wording contains the text, so the audit search works in both languages."""
    t = text.strip().casefold()
    pool = [ENTITIES, ACTIONS, cat.QUOTE_STATUSES, FIELDS, cat.SERVICE_NAMES, cat.DRIVERS, {k: (q["en"], q["ar"]) for k, q in qn.BY_ID.items()},
            {k: v[1:3] for k, v in cat.SETTINGS.items()}, {k: v[1:3] for k, v in security.PERMISSIONS.items()}]
    return sorted({k for d in pool for k, v in d.items() if t and any(t in str(x).casefold() for x in v[:2])}) if t else []
