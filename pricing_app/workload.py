"""Workload assessment: monthly volumes, completeness, alerts, complexity and hours.

Pure functions over a snapshot of the client's inputs, so an assessment can be re-performed at any time."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal as D

from . import catalog as cat
from .questionnaire import BY_ID, PEAK_IDS, QUESTIONS, applicable

Q2 = D("0.01")
CRITICAL_WEIGHT = 3
# Filing-period and registration limits, ZATCA VAT guidelines (sources: docs/PRICING_APP_AR.md): used for alerts only.
VAT_MONTHLY_OVER = D(40_000_000)
VAT_REGISTER_OVER = D(375_000)


def r2(x: D) -> D:
    return x.quantize(Q2, ROUND_HALF_UP)


def s(x: D | None) -> str | None:
    """Plain decimal text without trailing zeros."""
    if x is None:
        return None
    t = format(x, "f")
    return t.rstrip("0").rstrip(".") if "." in t else t


def required(inputs: dict) -> dict:
    return {k: v for k, v in inputs["services"].items() if v["required"]}


def in_scope(driver: str, services) -> bool:
    return any(x in services for x in cat.DRIVERS[driver][4])


def _weighted(a: dict, qid: str) -> tuple[D | None, str, str]:
    """Annual monthly average of a normal month and the peak months."""
    base = a.get(qid)
    if base is None:
        return None, "", ""
    peak, months = a.get(f"{qid}_peak"), a.get(f"{qid}_peak_months")
    if peak is None or months is None:
        return D(base), "", ""
    v = r2((D(base) * (12 - months) + D(peak) * months) / 12)
    return v, f"Average over the year: normal months {12 - months} × {base}, peak months {months} × {peak}", \
        f"متوسط السنة: الأشهر العادية {12 - months} × {base}، وأشهر الذروة {months} × {peak}"


def bank_gross(a: dict, banks: list[dict]) -> tuple[int | None, str, str]:
    n, total = a.get("bank_count"), a.get("bank_total")
    if n == 0:
        return 0, "No bank accounts", "لا توجد حسابات بنكية"
    full = bool(banks) and all(b["incoming"] is not None and b["outgoing"] is not None for b in banks)
    if full and n == len(banks):
        g = sum(b["incoming"] + b["outgoing"] for b in banks)
        return g, f"Movements: {g}, accounts: {n}", f"عدد الحركات: {g}، عدد الحسابات: {n}"
    if total is not None:
        return total, f"Stated total: {total} (accounts table incomplete)", f"الإجمالي المصرح به: {total} (جدول الحسابات غير مكتمل)"
    return None, "", ""


def volumes(inputs: dict) -> dict:
    """Driver -> {volume, note_en, note_ar}. volume is None while any input it needs is unanswered."""
    a, banks, client = inputs["answers"], inputs["banks"], inputs["client"]
    out: dict[str, dict] = {}

    def put(code, vol, en="", ar=""):
        out[code] = {"volume": s(vol if vol is None else D(vol)), "note_en": en, "note_ar": ar}

    def follow(parent, child):
        """Count that only exists when the parent answer is yes."""
        if a.get(parent) is None:
            return None
        return a.get(child) if a[parent] else 0

    sv, en, ar = _weighted(a, "sales_invoices")
    parts = [sv, a.get("sales_credit_notes"), a.get("sales_debit_notes")]
    put("sales", None if None in parts else sum(map(D, parts)),
        "Invoices + credit notes + debit notes" + (f"; invoices: {en}" if en else ""),
        "الفواتير + الإشعارات الدائنة + الإشعارات المدينة" + (f"؛ الفواتير: {ar}" if ar else ""))
    pv, en, ar = _weighted(a, "purch_invoices")
    parts = [pv, a.get("purch_expenses")]
    put("purchases", None if None in parts else sum(map(D, parts)),
        "Purchase + expense invoices; petty cash is counted under cash only" + (f"; purchases: {en}" if en else ""),
        "فواتير المشتريات + المصروفات؛ النثرية تحتسب ضمن النقدية فقط" + (f"؛ المشتريات: {ar}" if ar else ""))
    rec, pay, petty = follow("cash_has", "cash_receipts"), follow("cash_has", "cash_payments"), a.get("purch_petty")
    put("cash", None if None in (rec, pay, petty) else rec + max(pay, petty),
        "Receipts + the larger of cash payments and petty cash invoices (same movements, counted once)",
        "المقبوضات + الأكبر من عمليات الصرف النقدي أو فواتير النثرية (نفس الحركات وتحتسب مرة واحدة)")
    put("journals", a.get("je_count"), "Manual and recurring entries", "القيود اليدوية والمتكررة")
    gross, en, ar = bank_gross(a, banks)
    tr, cards = follow("bank_transfers_has", "bank_transfers"), follow("card_has", "card_txn")
    ok = None not in (gross, tr, cards) and tr * 2 <= gross
    put("bank", gross - tr + cards if ok else None,
        f"{en} − {tr} own-account transfers counted twice + {cards} card transactions" if ok else "",
        f"{ar} − {tr} تحويل داخلي مسجل مرتين + {cards} عملية بطاقة" if ok else "")
    put("bank_accounts", a.get("bank_count"))
    put("pos", follow("pos_has", "pos_settlements"), "Matching of settlements to sales and bank deposits", "مطابقة التسويات مع المبيعات وإيداعات البنك")
    put("payroll", a.get("emp_payroll"), "Employees our firm processes, not the total headcount", "الموظفون الذين يعالج المكتب رواتبهم وليس إجمالي الموظفين")
    put("skus", follow("inv_has", "inv_skus"))
    put("warehouses", follow("inv_has", "inv_warehouses"))
    put("assets", follow("fa_has", "fa_count"))
    put("leases", follow("lease_has", "lease_count"))
    br, cur = client.get("branches"), a.get("currencies")
    put("branches", None if br is None else max(br - 1, 0), "Branches after the first", "الفروع بعد الفرع الأول")
    put("currencies", None if cur is None else max(cur - 1, 0), "Currencies other than SAR", "العملات غير الريال")
    put("cleanup", follow("backlog", "backlog_months"))
    return out


def missing_inputs(inputs: dict) -> tuple[list[dict], int, int]:
    """Unanswered applicable items (critical first), completeness % and critical completeness %."""
    a, client, sv = inputs["answers"], inputs["client"], required(inputs)
    items = []   # (critical, answered, field, en, ar, section)
    for f, en, ar in (("cr_number", "Commercial registration number", "رقم السجل التجاري"),
                      ("activity_id", "Business activity", "النشاط الاقتصادي"), ("legal_type", "Legal entity type", "نوع المنشأة"),
                      ("fiscal_year_end", "Financial year-end", "نهاية السنة المالية"), ("contact", "Main contact", "جهة الاتصال الرئيسية")):
        items.append((f == "activity_id", client.get(f) is not None, f, en, ar, "client"))
    items.append(("BOOKKEEPING" in sv, client.get("branches") is not None, "branches", "Number of branches", "عدد الفروع", "client"))
    for q in QUESTIONS:
        if applicable(q, a):
            items.append((any(x in sv for x in q["critical_for"]), a.get(q["id"]) is not None, q["id"], q["en"], q["ar"], q["section"]))
            if q["peak"] and (a.get(q["id"] + "_peak") is None) != (a.get(q["id"] + "_peak_months") is None):
                items.append((in_scope("sales" if q["section"] == "sales" else "purchases", sv), False, q["id"] + "_peak",
                              f"{q['en']}: enter both the peak volume and the number of peak months",
                              f"{q['ar']}: أدخل حجم شهر الذروة وعدد أشهر الذروة معًا", q["section"]))
    if a.get("bank_count"):
        items.append((in_scope("bank", sv), bank_gross(a, inputs["banks"])[0] is not None, "bank_table",
                      "Monthly movements of every bank account", "الحركات الشهرية لكل حساب بنكي", "bank"))
    weight = lambda c: CRITICAL_WEIGHT if c else 1
    total = sum(weight(i[0]) for i in items)
    got = sum(weight(i[0]) for i in items if i[1])
    crit = [i for i in items if i[0]]
    crit_pct = 100 * sum(i[1] for i in crit) // len(crit) if crit and sv else 0
    miss = [{"critical": c, "field": f, "en": en, "ar": ar, "section": sec} for c, ok, f, en, ar, sec in items if not ok]
    return sorted(miss, key=lambda m: not m["critical"]), 100 * got // total, crit_pct


def documents(inputs: dict) -> list[dict]:
    """Documents that apply to this client. 'required' ones must be uploaded or waived before the final assessment."""
    a, sv, have = inputs["answers"], required(inputs), inputs["documents"]
    need = {"cr": True, "vat_cert": a.get("vat_registered") is True,
            "bank_statements": in_scope("bank", sv) and a.get("bank_count") != 0, "payroll_records": "PAYROLL" in sv,
            "inventory_reports": "INVENTORY" in sv}
    useful = {"address": True, "prev_fs": True, "tb": a.get("sys_has") is True, "coa": a.get("sys_coa") is True,
              "sales_samples": in_scope("sales", sv), "purchase_samples": in_scope("purchases", sv)}
    out = []
    for code, (en, ar) in cat.DOC_TYPES.items():
        if need.get(code) or useful.get(code):
            out.append({"type": code, "en": en, "ar": ar, "required": bool(need.get(code)), "state": have.get(code, "missing")})
    return out


def alerts(inputs: dict, vol: dict) -> list[dict]:
    a, sv, client, banks = inputs["answers"], required(inputs), inputs["client"], inputs["banks"]
    out = []

    def add(code, sev, en, ar):
        out.append({"code": code, "severity": sev, "en": en, "ar": ar})

    if not sv:
        add("NO_SERVICES", "critical", "No service has been selected.", "لم تُحدد أي خدمة مطلوبة.")
    n = a.get("bank_count")
    if n and bank_gross(a, banks)[0] is None:
        add("BANK_NO_MOVEMENTS", "critical" if in_scope("bank", sv) else "warning",
            f"Bank accounts: {n}, but their monthly movements are missing.", f"عدد الحسابات البنكية: {n}، ولم تُدخل حركاتها الشهرية.")
    if n is not None and banks and n != len(banks):
        add("BANK_COUNT", "warning", f"Stated bank accounts: {n}; accounts in the table: {len(banks)}.",
            f"عدد الحسابات المصرح به: {n}، والمدرج في الجدول: {len(banks)}.")
    if banks and n == len(banks) and a.get("bank_total") is not None and all(b["incoming"] is not None and b["outgoing"] is not None for b in banks):
        t = sum(b["incoming"] + b["outgoing"] for b in banks)
        if t != a["bank_total"]:
            add("BANK_TOTAL", "warning", f"Accounts table totals {t} movements but the stated total is {a['bank_total']}. The table is used.",
                f"إجمالي حركات جدول الحسابات: {t}، والإجمالي المصرح به: {a['bank_total']}. اعتُمد الجدول.")
    g = bank_gross(a, banks)[0]
    if g is not None and a.get("bank_transfers_has") and a.get("bank_transfers") is not None and a["bank_transfers"] * 2 > g:
        add("BANK_TRANSFERS", "critical", "Own-account transfers exceed half of all bank movements, which is not possible.",
            "التحويلات الداخلية تتجاوز نصف إجمالي الحركات، وهذا غير ممكن لأن كل تحويل يظهر مرتين.")
    if (a.get("bank_fx") or any(b["currency"] != "SAR" for b in banks)) and a.get("currencies") == 1:
        add("FX_ACCOUNTS", "warning", "There are foreign-currency accounts but only one currency is stated.", "توجد حسابات بعملات أجنبية مع التصريح بعملة واحدة فقط.")
    emp, pr = a.get("emp_total"), a.get("emp_payroll")
    if emp and "PAYROLL" not in sv and a.get("payroll_by") in (None, "none"):
        add("PAYROLL_OWNER", "warning", f"The client has {emp} employees, payroll is out of scope, and nobody is named as responsible for it.",
            f"عدد موظفي العميل: {emp}، وخدمة الرواتب غير مطلوبة ولم تُحدد الجهة المسؤولة عنها.")
    if emp is not None and pr is not None and pr > emp:
        add("PAYROLL_OVER", "critical" if "PAYROLL" in sv else "warning", "Employees in payroll exceed total employees.", "عدد الموظفين المعالجة رواتبهم أكبر من إجمالي الموظفين.")
    if "PAYROLL" in sv and pr == 0:
        add("PAYROLL_ZERO", "warning", "Payroll is requested for zero employees.", "خدمة الرواتب مطلوبة وعدد الموظفين صفر.")
    if emp is not None and a.get("emp_registered") is not None and a["emp_registered"] > emp:
        add("EMP_REGISTERED", "warning", "Registered employees exceed total employees.", "عدد الموظفين المسجلين أكبر من إجمالي الموظفين.")
    if a.get("inv_has"):
        if a.get("inv_system") is False:
            add("INV_NO_SYSTEM", "warning", "The client holds inventory without an inventory system.", "لدى العميل مخزون ولا يوجد نظام لإدارته.")
        if a.get("inv_method") == "none":
            add("INV_METHOD", "warning", "No inventory cost method is set; IAS 2 requires FIFO or weighted average for interchangeable items.",
                "لا توجد طريقة محددة لتكلفة المخزون؛ يتطلب IAS 2 استخدام FIFO أو المتوسط المرجح للأصناف المتماثلة.")
        if "INVENTORY" not in sv and "BOOKKEEPING" in sv:
            add("INV_SCOPE", "warning", "The client holds inventory but inventory accounting is out of scope.", "لدى العميل مخزون ومحاسبة المخزون خارج النطاق.")
    for code, has, en, ar in (("INVENTORY", "inv_has", "Inventory accounting", "محاسبة المخزون"), ("POS_REC", "pos_has", "POS reconciliation", "تسوية نقاط البيع"),
                              ("CLEANUP", "backlog", "Backlog cleanup", "معالجة الأعمال المتراكمة"), ("VAT", "vat_registered", "VAT filing", "إقرار ضريبة القيمة المضافة"),
                              ("WHT", "wht", "Withholding tax filing", "إقرار ضريبة الاستقطاع")):
        if code in sv and a.get(has) is False:
            add(f"SCOPE_{code}", "warning", f"{en} is requested, but the questionnaire says there is none.", f"خدمة «{ar}» مطلوبة بينما يفيد الاستبيان بعدم وجودها.")
    if a.get("fa_has") and "FIXED_ASSETS" in sv and a.get("fa_register") is False:
        add("FA_REGISTER", "warning", "There are fixed assets without a register; building one may need extra work.", "توجد أصول ثابتة دون سجل، وقد يتطلب إعداده عملًا إضافيًا.")
    if a.get("vat_registered"):
        if a.get("vat_period") is None:
            add("VAT_PERIOD", "critical" if "VAT" in sv else "warning", "Registered for VAT but the return period is not stated.", "العميل مسجل في ضريبة القيمة المضافة دون توضيح دورية الإقرارات.")
        elif "VAT" in sv and sv["VAT"]["frequency"] != a["vat_period"]:
            add("VAT_FREQ", "critical", "The VAT service frequency differs from the client's return period.", "دورية خدمة الإقرار تختلف عن دورية إقرارات العميل.")
        if a.get("vat_files") is False:
            add("VAT_NOT_FILING", "warning", "Registered for VAT but not filing returns.", "العميل مسجل في ضريبة القيمة المضافة ولا يقدم الإقرارات.")
        if a.get("vat_late"):
            add("VAT_LATE", "warning", "There are late VAT returns; they are not covered by the recurring fee.", "توجد إقرارات متأخرة، وهي غير مشمولة بالأتعاب الدورية.")
    rev = D(client["annual_revenue"]) if client.get("annual_revenue") else None
    if rev is not None:
        if rev > VAT_MONTHLY_OVER and a.get("vat_period") == "quarterly":
            add("VAT_40M", "warning", "Revenue is above SAR 40 million; ZATCA guidelines require monthly VAT returns.", "الإيرادات تتجاوز 40 مليون ريال؛ وتشير أدلة الهيئة إلى وجوب الإقرار الشهري.")
        if rev > VAT_REGISTER_OVER and a.get("vat_registered") is False:
            add("VAT_REG", "warning", "Revenue is above SAR 375,000 but the client is not registered for VAT. Check the registration duty.",
                "الإيرادات تتجاوز 375,000 ريال والعميل غير مسجل في ضريبة القيمة المضافة. يلزم التحقق من وجوب التسجيل.")
    if a.get("wht") and "WHT" not in sv:
        add("WHT_SCOPE", "warning", "Payments are subject to withholding tax but WHT filing is out of scope.", "توجد مدفوعات خاضعة لضريبة الاستقطاع والخدمة خارج النطاق.")
    if a.get("sys_has") and (a.get("sys_complete") is False or a.get("sys_regular") is False):
        add("BOOKS_STALE", "warning", "The client has an accounting system but the books are not up to date.", "العميل يستخدم نظامًا محاسبيًا لكن البيانات غير محدثة.")
    if a.get("sys_issues"):
        add("DATA_ISSUES", "warning", "The client reports problems in the accounting data.", "أفاد العميل بوجود مشاكل في البيانات المحاسبية.")
    br = client.get("branches")
    if a.get("multi_branch") and br is None:
        add("BRANCHES_MISSING", "critical", "There are several branches but their number is not stated.", "لدى العميل فروع متعددة ولم يوضح عددها.")
    if br is not None and a.get("multi_branch") is not None and a["multi_branch"] != (br > 1):
        add("BRANCHES_MISMATCH", "warning", f"The answer on multiple branches does not match the number of branches ({br}).", f"إجابة تعدد الفروع لا تتفق مع عدد الفروع المدخل ({br}).")
    if a.get("backlog"):
        m = a.get("backlog_months")
        if "CLEANUP" not in sv:
            add("BACKLOG_SCOPE", "warning", "There is an accounting backlog but historical cleanup is out of scope.", "توجد أعمال متراكمة ومعالجتها خارج النطاق.")
        if m and m >= 12:
            add("BACKLOG_YEARS", "warning", f"Months of accounting backlog: {m}.", f"عدد أشهر الأعمال المحاسبية المتراكمة: {m}.")
    if a.get("cash_has") is False and a.get("purch_petty"):
        add("PETTY_NO_CASH", "warning", "Petty cash invoices are stated but the client says there is no cash.", "توجد فواتير نثرية مع الإفادة بعدم وجود معاملات نقدية.")
    for qid, en, ar in (("sales_invoices", "sales", "المبيعات"), ("purch_invoices", "purchases", "المشتريات")):
        if a.get(qid) is not None and a.get(qid + "_peak") is not None and a[qid + "_peak"] < a[qid]:
            add(f"PEAK_{qid}", "warning", f"Peak-month {en} are lower than a normal month.", f"حجم {ar} في شهر الذروة أقل من الشهر العادي.")
    order = {"critical": 0, "warning": 1}
    return sorted(out, key=lambda x: order[x["severity"]])


def complexity(inputs: dict, vol: dict, cfg: dict) -> dict:
    a, client = inputs["answers"], inputs["client"]
    tx = [vol[d]["volume"] for d in ("sales", "purchases", "cash", "journals", "bank", "pos")]
    flag = lambda *ids: True if any(a.get(i) for i in ids) else (None if any(a.get(i) is None and applicable(BY_ID[i], a) for i in ids) else False)
    num = lambda d: None if vol[d]["volume"] is None else D(vol[d]["volume"])
    m = {"transactions": sum(D(v) for v in tx if v is not None) if any(v is not None for v in tx) else None,
         "payroll": num("payroll"), "skus": num("skus"), "warehouses": num("warehouses"), "branches": client.get("branches"),
         "currencies": a.get("currencies"), "bank_accounts": a.get("bank_count"),
         "systems": a.get("sys_count") if a.get("sys_has") else (None if a.get("sys_has") is None else 0),
         "cost_centers": a.get("cost_centers"), "production": flag("inv_wip"), "multi_entity": flag("multi_entity"),
         "intercompany": flag("rec_interco"), "projects": flag("projects"), "long_contracts": flag("long_contracts"),
         "foreign_ops": flag("foreign_ops"), "imports": flag("purch_import"), "ifrs16": flag("lease_has"),
         "related": flag("sales_related", "purch_related", "related_other"), "backlog": flag("backlog"), "data_issues": flag("sys_issues")}
    rows, unknown, score = [], [], 0
    for k, (en, ar) in cat.METRICS.items():
        v = m[k]
        if v is None or (k == "transactions" and None in tx):
            unknown.append({"metric": k, "en": en, "ar": ar})
            if v is None:
                continue
        v = D(int(v)) if isinstance(v, bool) else D(v)
        pts = max((f["points"] for f in cfg["factors"] if f["metric"] == k and v >= f["min_value"]), default=0)
        score += pts
        rows.append({"metric": k, "en": en, "ar": ar, "value": s(v), "points": pts, "flag": isinstance(m[k], bool)})
    level = max((l for l in cfg["levels"] if score >= l["min_score"]), key=lambda l: l["min_score"])["level"]
    return {"score": score, "level": level, "rows": rows, "unknown": unknown}


def hours(vol: dict, services: dict, level: str, cfg: dict, adjust: str | None = None) -> dict:
    """Volume × standard minutes + fixed hours. A missing standard is listed and leaves the total incomplete."""
    lv = next(l for l in cfg["levels"] if l["level"] == level)
    rows, missing = [], []

    def add(kind, code, names, monthly, volume, std, h, note=""):
        rows.append({"kind": kind, "code": code, "en": names[0], "ar": names[1], "monthly": monthly, "volume": volume,
                     "standard": std, "hours": s(h), "note": note})
        if h is None:
            missing.append({"code": code, "en": names[0], "ar": names[1]})

    for d, info in cat.DRIVERS.items():
        v = vol[d]["volume"]
        if in_scope(d, services) and v is not None and D(v) > 0:
            std = cfg["drivers"][d]["minutes_per_unit"]
            add("volume", d, info, d != "cleanup", v, std, None if std is None else r2(D(v) * D(std) / 60))
    for code, sv in services.items():
        svc = cfg["services"][code]
        std, freq = svc["fixed_hours"], sv["frequency"]
        h = None
        if std is not None:
            h = D(std) * (D(cat.FREQ[freq]) / 12 if freq in cat.FREQ else 1)
            h = r2(h * D(lv["hours_multiplier"])) if code in ("MONTH_END", "YEAR_END") else r2(h)
        add("fixed", code, (svc["name_en"], svc["name_ar"]), freq != "one_time", freq, std, h)
    if adjust:
        add("adjust", "ADJUST", ("Reviewer adjustment", "تعديل المراجع"), True, "", None, D(adjust))
    tot = lambda m: s(sum((D(r["hours"]) for r in rows if r["monthly"] is m and r["hours"] is not None), D(0)))
    return {"rows": rows, "monthly": tot(True), "one_time": tot(False), "missing": missing, "complete": not missing}


def evaluate(inputs: dict, cfg: dict, overrides: dict | None = None, adjust: str | None = None) -> dict:
    vol = volumes(inputs)
    for d, o in (overrides or {}).items():
        vol[d]["questionnaire_volume"] = vol[d]["volume"]
        vol[d]["volume"] = o["override"]
        vol[d]["override_reason"] = o["override_reason"]
    miss, completeness, crit_pct = missing_inputs(inputs)
    docs = documents(inputs)
    al = alerts(inputs, vol)
    cx = complexity(inputs, vol, cfg)
    sv = required(inputs)
    doc_pct = 100 * sum(d["state"] == "uploaded" for d in docs) // len(docs) if docs else 0
    warn = sum(x["severity"] == "warning" for x in al)
    consistency = 0 if any(x["severity"] == "critical" for x in al) else max(0, 100 - 20 * warn)
    parts = [{"en": "Essential answers", "ar": "الإجابات الجوهرية", "weight": 60, "pct": crit_pct},
             {"en": "Supporting documents received", "ar": "المستندات الداعمة المستلمة", "weight": 25, "pct": doc_pct},
             {"en": "Consistency (−20 per warning)", "ar": "اتساق البيانات (−20 لكل ملاحظة)", "weight": 15, "pct": consistency}]
    return {"volumes": vol, "scope": {d: in_scope(d, sv) for d in cat.DRIVERS}, "missing": miss, "documents": docs, "alerts": al,
            "completeness": completeness, "confidence": sum(p["weight"] * p["pct"] for p in parts) // 100,
            "confidence_parts": parts, "complexity": cx, "hours": hours(vol, sv, cx["level"], cfg, adjust)}


def blockers(result: dict) -> list[dict]:
    """What stops an assessment from becoming final."""
    out = [{"en": f"Missing answer: {m['en']}", "ar": f"إجابة ناقصة: {m['ar']}"} for m in result["missing"] if m["critical"]]
    out += [{"en": a["en"], "ar": a["ar"]} for a in result["alerts"] if a["severity"] == "critical"]
    out += [{"en": f"Required document missing: {d['en']}", "ar": f"مستند مطلوب ناقص: {d['ar']}"}
            for d in result["documents"] if d["required"] and d["state"] == "missing"]
    return out


assert not PEAK_IDS & set(BY_ID)
