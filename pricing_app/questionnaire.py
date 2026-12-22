"""KYC questionnaire definition and answer validation.

Each fact is asked once: branches come from the client form, POS existence from the sales section. An unanswered question
has no row in kyc_responses and is reported as missing; it is never read as zero or "no"."""
from __future__ import annotations

from .errors import AppError

SECTIONS = {
    "system": ("Accounting system", "النظام المحاسبي"), "sales": ("Sales transactions", "عمليات المبيعات"),
    "purchases": ("Purchase transactions", "عمليات المشتريات"), "bank": ("Bank transactions", "العمليات البنكية"),
    "payroll": ("Employees & payroll", "الموظفون والرواتب"), "inventory": ("Inventory", "المخزون"),
    "assets": ("Fixed assets", "الأصول الثابتة"), "cash": ("Cash & petty cash", "النقدية والعهد"),
    "journals": ("Journal entries & reconciliations", "القيود والتسويات"),
    "other": ("Other requirements", "متطلبات محاسبية أخرى"), "tax": ("Tax & compliance", "الامتثال الضريبي والزكوي"),
}

SYSTEMS = ["Odoo", "QuickBooks", "Zoho Books", "Xero", "SAP", "Oracle", "Daftra", "Qoyod", "Wafeq", "Excel"]
_SYS = [(s, s, s) for s in SYSTEMS] + [("other", "Other", "أخرى")]
_B, _N, _T, _S = "bool", "int", "text", "select"


def _q(id, section, type, en, ar, *, when=None, crit=(), options=None, peak=False, minimum=0):
    """when: list of (question, expected answer) that must all hold. crit: services for which the answer is essential."""
    return {"id": id, "section": section, "type": type, "en": en, "ar": ar, "when": when or [], "critical_for": list(crit),
            "options": options or [], "peak": peak, "min": minimum}


BK = ("BOOKKEEPING",)
_sys, _pos, _inv, _fa = [("sys_has", True)], [("pos_has", True)], [("inv_has", True)], [("fa_has", True)]
_cash, _vat, _emp = [("cash_has", True)], [("vat_registered", True)], []

QUESTIONS = [
    # A. Accounting system
    _q("sys_has", "system", _B, "Does the company use an accounting system?", "هل تستخدم الشركة نظامًا محاسبيًا حاليًا؟", crit=BK),
    _q("sys_name", "system", _S, "Which system?", "ما اسم النظام؟", when=_sys, options=_SYS),
    _q("sys_name_other", "system", _T, "Name of the other system", "اسم النظام الآخر", when=[*_sys, ("sys_name", "other")]),
    _q("sys_count", "system", _N, "How many separate systems hold accounting data (ERP, POS, store, payroll…)?", "كم عدد الأنظمة المنفصلة التي تحتوي بيانات محاسبية (نظام محاسبي، نقاط بيع، متجر، رواتب…)؟", when=_sys, minimum=1),
    _q("sys_regular", "system", _B, "Is it active and used regularly?", "هل النظام مفعّل ويستخدم بشكل منتظم؟", when=_sys),
    _q("sys_complete", "system", _B, "Are the books fully recorded and up to date?", "هل الحسابات مسجلة بالكامل ومحدّثة؟", when=_sys),
    _q("sys_coa", "system", _B, "Is there a chart of accounts?", "هل يوجد دليل حسابات (Chart of Accounts)؟", when=_sys),
    _q("sys_opening", "system", _B, "Are opening balances recorded?", "هل توجد أرصدة افتتاحية (Opening Balances)؟", when=_sys),
    _q("sys_bank_link", "system", _B, "Is it connected to the banks?", "هل النظام مرتبط بالبنوك؟", when=_sys),
    _q("sys_integration", "system", _B, "Is it integrated with POS or e-commerce?", "هل يوجد تكامل مع نقاط البيع أو المتجر الإلكتروني؟", when=_sys),
    _q("sys_issues", "system", _B, "Are there problems in the accounting data?", "هل توجد مشاكل في البيانات المحاسبية؟", when=_sys),
    _q("sys_since", "system", "date", "Since when has the system been used?", "منذ متى تستخدم الشركة هذا النظام؟", when=_sys),
    # B. Sales
    _q("sales_invoices", "sales", _N, "Sales invoices in a normal month", "عدد فواتير المبيعات في الشهر العادي", crit=("BOOKKEEPING", "AR"), peak=True),
    _q("sales_credit_notes", "sales", _N, "Credit notes per month", "عدد الإشعارات الدائنة (Credit Notes) شهريًا", crit=("BOOKKEEPING", "AR")),
    _q("sales_debit_notes", "sales", _N, "Debit notes and adjustments per month", "عدد الإشعارات المدينة (Debit Notes) والتسويات شهريًا", crit=("BOOKKEEPING", "AR")),
    _q("sales_channels", "sales", _N, "Number of sales channels", "عدد قنوات البيع"),
    _q("pos_has", "sales", _B, "Does the company use point-of-sale (POS) devices?", "هل تستخدم الشركة أجهزة نقاط البيع (POS)؟", crit=("POS_REC",)),
    _q("sales_online", "sales", _B, "Are there online sales?", "هل توجد مبيعات إلكترونية؟"),
    _q("multi_branch", "sales", _B, "Is there more than one branch?", "هل يوجد أكثر من فرع؟"),
    _q("sales_related", "sales", _B, "Are there sales to related parties?", "هل توجد مبيعات لأطراف ذات علاقة؟"),
    _q("sales_credit", "sales", _B, "Are there credit sales and customer accounts?", "هل توجد مبيعات آجلة وحسابات عملاء؟"),
    _q("sales_customers", "sales", _N, "Active customers", "عدد العملاء النشطين", when=[("sales_credit", True)]),
    # C. Purchases
    _q("purch_invoices", "purchases", _N, "Purchase invoices in a normal month", "عدد فواتير المشتريات في الشهر العادي", crit=("BOOKKEEPING", "AP"), peak=True),
    _q("purch_expenses", "purchases", _N, "Expense invoices per month (without petty cash)", "عدد فواتير المصروفات شهريًا (دون النثرية)", crit=("BOOKKEEPING", "AP")),
    _q("purch_petty", "purchases", _N, "Petty cash invoices per month", "عدد فواتير المصروفات النثرية شهريًا", crit=BK),
    _q("purch_suppliers", "purchases", _N, "Active suppliers", "عدد الموردين النشطين"),
    _q("purch_po", "purchases", _B, "Are purchase orders used?", "هل توجد أوامر شراء؟"),
    _q("purch_local", "purchases", _B, "Are there local purchases?", "هل توجد مشتريات محلية؟"),
    _q("purch_import", "purchases", _B, "Are there foreign purchases or imports?", "هل توجد مشتريات خارجية أو استيراد؟"),
    _q("purch_related", "purchases", _B, "Are there purchases from related parties?", "هل توجد مشتريات من أطراف ذات علاقة؟"),
    _q("purch_matching", "purchases", _B, "Are supplier invoices reviewed and matched?", "هل تتم مراجعة فواتير الموردين ومطابقتها؟"),
    # D. Bank (per-account movements are entered in the bank accounts table)
    _q("bank_count", "bank", _N, "Number of bank accounts", "عدد الحسابات البنكية", crit=("BOOKKEEPING", "BANK_REC")),
    _q("bank_total", "bank", _N, "Total monthly movements of all accounts, per the bank statements", "إجمالي الحركات الشهرية لكل الحسابات حسب كشوف البنك"),
    _q("bank_transfers_has", "bank", _B, "Are there transfers between the company's own accounts?", "هل توجد تحويلات بين حسابات الشركة؟", crit=("BOOKKEEPING", "BANK_REC")),
    _q("bank_transfers", "bank", _N, "Own-account transfers per month (each transfer counted once)", "عدد التحويلات بين حسابات الشركة شهريًا (كل تحويل مرة واحدة)", when=[("bank_transfers_has", True)], crit=("BOOKKEEPING", "BANK_REC")),
    _q("card_has", "bank", _B, "Does the company have credit cards?", "هل توجد بطاقات ائتمانية للشركة؟", crit=("BOOKKEEPING", "BANK_REC")),
    _q("card_txn", "bank", _N, "Card transactions per month (not in the accounts table)", "عدد عمليات البطاقات شهريًا (غير المدرجة في جدول الحسابات)", when=[("card_has", True)], crit=("BOOKKEEPING", "BANK_REC")),
    _q("pos_accounts", "bank", _N, "Number of POS merchant accounts", "عدد حسابات نقاط البيع", when=_pos),
    _q("pos_settlements", "bank", _N, "POS settlements per month", "عدد تسويات نقاط البيع شهريًا", when=_pos, crit=("POS_REC",)),
    _q("bank_loans", "bank", _B, "Are there bank loans or facilities?", "هل توجد تمويلات أو قروض بنكية؟"),
    _q("bank_fx", "bank", _B, "Are there foreign-currency accounts?", "هل توجد حسابات بنكية بعملات أجنبية؟"),
    # E. Payroll
    _q("emp_total", "payroll", _N, "Total employees", "إجمالي عدد الموظفين"),
    _q("emp_registered", "payroll", _N, "Employees registered with the company", "عدد الموظفين المسجلين على الشركة"),
    _q("emp_payroll", "payroll", _N, "Employees whose payroll our firm will process monthly", "عدد الموظفين الذين سيعالج مكتبنا رواتبهم شهريًا", crit=("PAYROLL",)),
    _q("payroll_by", "payroll", _S, "Who processes payroll now?", "من يتولى معالجة الرواتب حاليًا؟", options=[("internal", "Client staff", "موظفو العميل"), ("provider", "Another provider", "مقدم خدمة آخر"), ("none", "Nobody", "لا أحد")]),
    _q("payroll_system", "payroll", _B, "Is there a payroll system?", "هل يوجد نظام رواتب؟"),
    _q("payroll_system_name", "payroll", _T, "Payroll system name", "اسم نظام الرواتب", when=[("payroll_system", True)]),
    _q("emp_allowances", "payroll", _B, "Are there allowances and commissions?", "هل توجد بدلات وعمولات؟"),
    _q("emp_overtime", "payroll", _B, "Is there overtime?", "هل توجد ساعات عمل إضافية؟"),
    _q("emp_loans", "payroll", _B, "Are there employee advances and dues?", "هل توجد سلف أو مستحقات للموظفين؟"),
    _q("emp_eos", "payroll", _B, "Are there end-of-service benefits?", "هل توجد مستحقات نهاية خدمة؟"),
    _q("emp_bonus", "payroll", _B, "Are there bonuses and incentives?", "هل توجد مكافآت وحوافز؟"),
    _q("emp_attendance", "payroll", _B, "Is there an attendance system?", "هل يوجد نظام حضور وانصراف؟"),
    _q("payroll_monthly", "payroll", _B, "Is payroll run every month?", "هل تتم معالجة مسيرات الرواتب شهريًا؟"),
    _q("emp_turnover", "payroll", _B, "Are hires and terminations frequent?", "هل توجد عمليات توظيف أو إنهاء خدمات بشكل متكرر؟"),
    # F. Inventory
    _q("inv_has", "inventory", _B, "Does the company hold inventory?", "هل يوجد مخزون؟", crit=("INVENTORY",)),
    _q("inv_nature", "inventory", _T, "Nature of the inventory", "طبيعة المخزون", when=_inv),
    _q("inv_skus", "inventory", _N, "Number of items (SKUs)", "عدد الأصناف (SKUs)", when=_inv, crit=("INVENTORY",)),
    _q("inv_warehouses", "inventory", _N, "Number of warehouses", "عدد المستودعات", when=_inv, crit=("INVENTORY",)),
    _q("inv_system", "inventory", _B, "Is there an inventory system?", "هل يوجد نظام لإدارة المخزون؟", when=_inv),
    _q("inv_method", "inventory", _S, "Inventory valuation method", "طريقة تقييم المخزون", when=_inv, options=[("fifo", "FIFO", "الوارد أولًا صادر أولًا (FIFO)"), ("wavg", "Weighted average", "المتوسط المرجح"), ("none", "Not determined", "غير محددة")]),
    _q("inv_counts", "inventory", _B, "Are there periodic stock counts?", "هل توجد عمليات جرد دورية؟", when=_inv),
    _q("inv_transit", "inventory", _B, "Are there goods in transit?", "هل توجد بضاعة بالطريق؟", when=_inv),
    _q("inv_wip", "inventory", _B, "Are there raw materials and work in progress?", "هل توجد مواد خام وإنتاج تحت التشغيل؟", when=_inv),
    _q("inv_finished", "inventory", _B, "Are there finished goods?", "هل توجد منتجات تامة الصنع؟", when=_inv),
    _q("inv_valuation", "inventory", _B, "Is an inventory valuation report prepared?", "هل يتم إعداد تقرير تقييم المخزون؟", when=_inv),
    _q("inv_linked", "inventory", _B, "Is inventory linked to sales and purchases?", "هل المخزون مرتبط بالمبيعات والمشتريات؟", when=_inv),
    # G. Fixed assets
    _q("fa_has", "assets", _B, "Does the company have fixed assets?", "هل توجد أصول ثابتة؟", crit=("FIXED_ASSETS",)),
    _q("fa_count", "assets", _N, "Number of fixed assets", "عدد الأصول الثابتة", when=_fa, crit=("FIXED_ASSETS",)),
    _q("fa_register", "assets", _B, "Is there a fixed assets register?", "هل يوجد سجل أصول ثابتة؟", when=_fa),
    _q("fa_depreciation", "assets", _B, "Is depreciation calculated monthly?", "هل يتم احتساب الإهلاك شهريًا؟", when=_fa),
    _q("fa_vehicles", "assets", _B, "Are there vehicles, equipment or machinery?", "هل توجد سيارات أو معدات أو آلات؟", when=_fa),
    _q("fa_cip", "assets", _B, "Are there assets under construction?", "هل توجد أصول تحت الإنشاء؟", when=_fa),
    _q("fa_disposals", "assets", _B, "Are there asset sales or disposals?", "هل توجد عمليات بيع أو استبعاد للأصول؟", when=_fa),
    _q("lease_has", "assets", _B, "Are there leases to account for under IFRS 16?", "هل توجد عقود إيجار تحتاج إلى معالجة وفق IFRS 16؟", crit=("FIXED_ASSETS",)),
    _q("lease_count", "assets", _N, "Number of such leases", "عدد هذه العقود", when=[("lease_has", True)], crit=("FIXED_ASSETS",)),
    # H. Cash
    _q("cash_has", "cash", _B, "Are there cash transactions?", "هل توجد معاملات نقدية؟", crit=BK),
    _q("cash_floats", "cash", _N, "Number of petty cash floats", "عدد العهد النقدية", when=_cash),
    _q("cash_receipts", "cash", _N, "Cash receipts per month", "عدد عمليات القبض النقدي شهريًا", when=_cash, crit=BK),
    _q("cash_payments", "cash", _N, "Cash payments per month (including petty cash)", "عدد عمليات الصرف النقدي شهريًا (شاملة النثرية)", when=_cash, crit=BK),
    _q("cash_avg_value", "cash", _N, "Average value of a cash movement (SAR)", "متوسط قيمة الحركة النقدية (ريال)", when=_cash),
    _q("cash_settlements", "cash", _B, "Are floats settled?", "هل توجد تسويات للعهد؟", when=_cash),
    _q("cash_branches", "cash", _B, "Is there a main safe and branch safes?", "هل توجد خزينة رئيسية وخزائن فروع؟", when=_cash),
    # I. Journals
    _q("je_count", "journals", _N, "Manual and recurring journal entries per month (not system-generated)", "عدد القيود اليدوية والمتكررة شهريًا (غير المولّدة آليًا)", crit=BK),
    _q("je_manual", "journals", _B, "Are entries prepared manually?", "هل يتم إعداد القيود يدويًا؟"),
    _q("je_recurring", "journals", _B, "Are there recurring entries?", "هل توجد قيود متكررة؟"),
    _q("rec_monthly", "journals", _B, "Are monthly reconciliations done?", "هل توجد عمليات تسوية شهرية؟"),
    _q("rec_bank", "journals", _B, "Is bank reconciliation done?", "هل تتم التسوية البنكية؟"),
    _q("rec_customers", "journals", _B, "Is customer reconciliation done?", "هل تتم مطابقة أرصدة العملاء؟"),
    _q("rec_suppliers", "journals", _B, "Is supplier reconciliation done?", "هل تتم مطابقة أرصدة الموردين؟"),
    _q("rec_interco", "journals", _B, "Are there intercompany reconciliations?", "هل توجد تسويات بين شركات المجموعة؟"),
    _q("backlog", "journals", _B, "Is there a backlog that needs correction?", "هل توجد أعمال متراكمة تحتاج إلى تصحيح؟", crit=("BOOKKEEPING", "CLEANUP")),
    _q("backlog_months", "journals", _N, "Months of backlog", "عدد أشهر الأعمال المتراكمة", when=[("backlog", True)], crit=("BOOKKEEPING", "CLEANUP"), minimum=1),
    # J. Other
    _q("currencies", "other", _N, "Number of currencies used, including SAR", "عدد العملات المستخدمة شاملة الريال", crit=BK, minimum=1),
    _q("cost_centers", "other", _N, "Number of cost centres", "عدد مراكز التكلفة"),
    _q("projects", "other", _B, "Is project accounting needed?", "هل تحتاج الشركة إلى محاسبة المشاريع (Project Accounting)؟"),
    _q("long_contracts", "other", _B, "Are there long-term contracts?", "هل توجد عقود طويلة الأجل؟"),
    _q("related_other", "other", _B, "Are there other related-party transactions (loans, shared costs)?", "هل توجد معاملات أخرى مع أطراف ذات علاقة (قروض، تكاليف مشتركة)؟"),
    _q("foreign_ops", "other", _B, "Are there operations outside the Kingdom?", "هل توجد عمليات خارج المملكة؟"),
    _q("multi_entity", "other", _B, "Are there several companies or subsidiaries?", "هل توجد عدة شركات أو شركات تابعة؟"),
    # Tax
    _q("vat_registered", "tax", _B, "Is the entity registered for VAT?", "هل المنشأة مسجلة في ضريبة القيمة المضافة؟", crit=("VAT",)),
    _q("vat_files", "tax", _B, "Does it file VAT returns?", "هل تقدم المنشأة إقرارات ضريبة القيمة المضافة؟", when=_vat),
    _q("vat_period", "tax", _S, "VAT return period", "دورية الإقرار", when=_vat, crit=("VAT",), options=[("monthly", "Monthly", "شهري"), ("quarterly", "Quarterly", "ربع سنوي")]),
    _q("vat_late", "tax", _B, "Are there late returns?", "هل توجد إقرارات متأخرة؟", when=_vat),
    _q("zatca_due", "tax", _B, "Are there amounts due to ZATCA?", "هل توجد مبالغ مستحقة لهيئة الزكاة والضريبة والجمارك؟"),
    _q("wht", "tax", _B, "Are there payments subject to withholding tax?", "هل توجد مدفوعات خاضعة لضريبة الاستقطاع (WHT)؟", crit=("WHT",)),
    _q("zakat", "tax", _B, "Are there zakat obligations?", "هل توجد التزامات زكوية؟", crit=("ZAKAT",)),
    _q("income_tax", "tax", _B, "Are there income tax obligations?", "هل توجد التزامات متعلقة بضريبة الدخل؟", crit=("ZAKAT",)),
    _q("einvoicing", "tax", _B, "Does it use e-invoicing?", "هل تستخدم المنشأة الفوترة الإلكترونية؟", crit=("EINVOICE",)),
    _q("einvoicing_issues", "tax", _B, "Are there problems integrating with ZATCA?", "هل تواجه المنشأة مشاكل في الربط مع الهيئة؟", when=[("einvoicing", True)]),
    _q("tax_audits", "tax", _B, "Have there been earlier tax audits or reviews?", "هل توجد فحوصات أو مراجعات ضريبية سابقة؟"),
]
BY_ID = {q["id"]: q for q in QUESTIONS}
PEAK_IDS = {f"{q['id']}{s}" for q in QUESTIONS if q["peak"] for s in ("_peak", "_peak_months")}


def peak_label(qid: str) -> tuple[str, str]:
    q, months = BY_ID[qid.split("_peak")[0]], qid.endswith("_months")
    return f"{q['en']} – {'peak months a year' if months else 'peak-month volume'}", f"{q['ar']} – {'عدد أشهر الذروة' if months else 'حجم شهر الذروة'}"


def applicable(q: dict, answers: dict) -> bool:
    """A follow-up applies only when its parent questions apply and carry the expected answer."""
    return all(answers.get(p) == v and applicable(BY_ID[p], answers) for p, v in q["when"])


def clean(qid: str, value):
    """Validate one answer. None clears it (back to 'not answered')."""
    if value is None or value == "":
        return None
    if qid in PEAK_IDS:
        q = {"type": _N, "min": 1, "en": peak_label(qid)[0], "ar": peak_label(qid)[1]}
        hi = 11 if qid.endswith("_months") else 10_000_000
    elif qid in BY_ID:
        q, hi = BY_ID[qid], 10_000_000
    else:
        raise AppError(400, f"Unknown question: {qid}", f"سؤال غير معروف: {qid}")
    bad = AppError(422, f"Invalid answer: {q['en']}", f"إجابة غير صحيحة: {q['ar']}", question=qid)
    t = q["type"]
    if t == _B:
        if not isinstance(value, bool):
            raise bad
    elif t == _N:
        if isinstance(value, bool) or not isinstance(value, int) or not q["min"] <= value <= hi:
            raise bad
    elif t == _S:
        if value not in [o[0] for o in q["options"]]:
            raise bad
    elif t == "date":
        from datetime import date
        try:
            value = date.fromisoformat(value).isoformat()
        except (TypeError, ValueError):
            raise bad from None
    else:
        if not isinstance(value, str) or len(value) > 500:
            raise bad
        value = value.strip() or None
    return value
