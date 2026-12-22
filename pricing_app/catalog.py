"""Reference lists: services, work drivers, complexity metrics, documents, client statuses and settings.

No price, hourly cost, processing time or tax rate is seeded: those cells start empty and block a final quote until the
firm enters them. The complexity points below are a *proposed* starting rule set; it is not usable in a final quote until
an authorised user approves it in the pricing configuration."""
from __future__ import annotations

import shutil
import sqlite3

from . import config

LEGAL_TYPES = {
    "llc": ("Limited liability company", "شركة ذات مسؤولية محدودة"),
    "jsc": ("Joint stock company", "شركة مساهمة"),
    "sjsc": ("Simplified joint stock company", "شركة مساهمة مبسطة"),
    "limited_partnership": ("Limited partnership", "شركة توصية بسيطة"),
    "general_partnership": ("General partnership", "شركة تضامن"),
    "sole": ("Sole proprietorship", "مؤسسة فردية"),
    "branch": ("Branch office", "فرع شركة"),
    "other": ("Other", "أخرى"),
}

ACTIVITIES = [("Trading", "تجارة"), ("Retail", "تجارة تجزئة"), ("Wholesale", "تجارة جملة"), ("Manufacturing", "تصنيع"),
              ("Construction", "إنشاءات"), ("Contracting", "مقاولات"), ("Restaurants & Cafes", "مطاعم ومقاهٍ"),
              ("Professional Services", "خدمات مهنية"), ("Real Estate", "عقارات"), ("E-commerce", "تجارة إلكترونية"),
              ("Logistics & Transportation", "نقل وخدمات لوجستية"), ("Technology", "تقنية"),
              ("Healthcare", "رعاية صحية"), ("Other", "أخرى")]

STATUSES = {
    "lead": ("Prospect", "عميل محتمل"),
    "questionnaire_sent": ("Questionnaire sent", "أُرسل الاستبيان"),
    "questionnaire_completed": ("Questionnaire completed", "اكتمل الاستبيان"),
    "assessment_completed": ("Assessment completed", "اكتمل التقييم"),
    "quote_pending": ("Quote pending approval", "عرض بانتظار الاعتماد"),
    "quote_sent": ("Quote sent", "أُرسل العرض"),
    "negotiation": ("Negotiation", "تفاوض"),
    "contract_signed": ("Contract signed", "وُقّع العقد"),
    "active": ("Active client", "عميل نشط"),
    "on_hold": ("On hold", "معلّق"),
    "closed": ("Closed", "مغلق"),
}
QUOTE_STATUSES = {
    "draft": ("Draft", "مسودة"), "pending_approval": ("Pending approval", "بانتظار الاعتماد"), "approved": ("Approved", "معتمد"), "sent": ("Sent", "مُرسل"),
    "accepted": ("Accepted", "مقبول"), "rejected": ("Rejected", "مرفوض"), "superseded": ("Withdrawn or replaced", "مسحوب أو مستبدل"),
}
# Moves a user makes by hand. The others happen only through the questionnaire, assessment and quote actions.
MANUAL_MOVES = {
    "lead": ["questionnaire_sent", "on_hold", "closed"],
    "questionnaire_sent": ["on_hold", "closed"],
    "questionnaire_completed": ["on_hold", "closed"],
    "assessment_completed": ["on_hold", "closed"],
    "quote_pending": ["on_hold", "closed"],
    "quote_sent": ["negotiation", "on_hold", "closed"],
    "negotiation": ["on_hold", "closed"],
    "contract_signed": ["active", "on_hold", "closed"],
    "active": ["on_hold", "closed"],
    "on_hold": ["resume", "closed"],
    "closed": ["lead"],
}

FREQ = {"monthly": 12, "quarterly": 4, "annual": 1}
FREQ_LABELS = {"monthly": ("Monthly", "شهري"), "quarterly": ("Quarterly", "ربع سنوي"),
               "annual": ("Annual", "سنوي"), "one_time": ("One-time", "مرة واحدة")}
RESPONSIBILITY = {"full": ("Firm does all the work", "المكتب ينفذ العمل كاملًا"),
                  "shared": ("Shared with client staff", "مشترك مع موظفي العميل"),
                  "review": ("Review only", "مراجعة فقط")}

# code, English, Arabic, category, default frequency, one-time bucket
SERVICES = [
    ("BOOKKEEPING", "Monthly bookkeeping", "مسك الدفاتر الشهري", "recurring", "monthly", None),
    ("AP", "Accounts payable", "حسابات الموردين", "recurring", "monthly", None),
    ("AR", "Accounts receivable", "حسابات العملاء", "recurring", "monthly", None),
    ("BANK_REC", "Bank reconciliation", "التسويات البنكية", "recurring", "monthly", None),
    ("POS_REC", "POS reconciliation", "تسويات نقاط البيع", "recurring", "monthly", None),
    ("PAYROLL", "Payroll processing", "معالجة الرواتب", "recurring", "monthly", None),
    ("INVENTORY", "Inventory accounting", "محاسبة المخزون", "recurring", "monthly", None),
    ("FIXED_ASSETS", "Fixed assets management", "إدارة الأصول الثابتة", "recurring", "monthly", None),
    ("VAT", "VAT return preparation & filing", "إعداد وتقديم إقرار ضريبة القيمة المضافة", "compliance", "quarterly", None),
    ("WHT", "Withholding tax filing", "إقرارات ضريبة الاستقطاع", "compliance", "monthly", None),
    ("ZAKAT", "Zakat & income tax support", "دعم الزكاة وضريبة الدخل", "compliance", "annual", None),
    ("EINVOICE", "E-invoicing compliance support", "دعم الامتثال للفوترة الإلكترونية", "compliance", "monthly", None),
    ("ZATCA_SUPPORT", "ZATCA correspondence support", "دعم المراسلات مع هيئة الزكاة والضريبة والجمارك", "compliance", "monthly", None),
    ("REPORTS", "Monthly financial reports", "التقارير المالية الشهرية", "recurring", "monthly", None),
    ("FS", "Financial statements preparation", "إعداد القوائم المالية", "recurring", "annual", None),
    ("MONTH_END", "Month-End closing", "الإقفال الشهري", "recurring", "monthly", None),
    ("YEAR_END", "Year-End closing", "الإقفال السنوي", "recurring", "annual", None),
    ("MGMT_REPORTS", "Management reporting", "التقارير الإدارية", "recurring", "monthly", None),
    ("BUDGET", "Budgeting & forecasting", "الموازنات والتوقعات", "recurring", "annual", None),
    ("SYSTEM_SETUP", "Accounting system setup", "إعداد النظام المحاسبي", "one_time", "one_time", "implementation"),
    ("COA_SETUP", "Chart of accounts setup", "إعداد دليل الحسابات", "one_time", "one_time", "setup"),
    ("OPENING_BAL", "Opening balances review", "مراجعة الأرصدة الافتتاحية", "one_time", "one_time", "setup"),
    ("CLEANUP", "Historical bookkeeping cleanup", "معالجة الأعمال المحاسبية المتراكمة", "one_time", "one_time", "cleanup"),
]
SERVICE_NAMES = {s[0]: (s[1], s[2]) for s in SERVICES}
BUCKETS = {"setup": ("One-time setup fee", "أتعاب الإعداد لمرة واحدة"),
           "implementation": ("Accounting system implementation fee", "أتعاب تطبيق النظام المحاسبي"),
           "cleanup": ("Historical cleanup fee", "أتعاب معالجة الأعمال المتراكمة")}

# Work drivers. A driver is charged once, when any of its services is in scope.
# code: (English, Arabic, unit en, unit ar, services, price section)
DRIVERS = {
    "sales": ("Sales processing", "معالجة المبيعات", "documents", "مستند", ("BOOKKEEPING", "AR"), "transactions"),
    "purchases": ("Purchase processing", "معالجة المشتريات والمصروفات", "documents", "مستند", ("BOOKKEEPING", "AP"), "transactions"),
    "cash": ("Cash transactions", "الحركات النقدية", "movements", "حركة", ("BOOKKEEPING",), "transactions"),
    "journals": ("Journal entries", "القيود اليدوية والمتكررة", "entries", "قيد", ("BOOKKEEPING",), "transactions"),
    "bank": ("Bank transactions", "الحركات البنكية", "movements", "حركة", ("BOOKKEEPING", "BANK_REC"), "reconciliation"),
    "bank_accounts": ("Bank accounts reconciled", "الحسابات البنكية المسوّاة", "accounts", "حساب", ("BANK_REC",), "reconciliation"),
    "pos": ("POS settlements", "تسويات نقاط البيع", "settlements", "تسوية", ("POS_REC",), "reconciliation"),
    "payroll": ("Employees processed", "الموظفون المعالجة رواتبهم", "employees", "موظف", ("PAYROLL",), "payroll"),
    "skus": ("Inventory items (SKUs)", "أصناف المخزون", "items", "صنف", ("INVENTORY",), "assets"),
    "warehouses": ("Warehouses", "المستودعات", "warehouses", "مستودع", ("INVENTORY",), "assets"),
    "assets": ("Fixed assets", "الأصول الثابتة", "assets", "أصل", ("FIXED_ASSETS",), "assets"),
    "leases": ("Lease contracts (IFRS 16)", "عقود الإيجار (IFRS 16)", "contracts", "عقد", ("FIXED_ASSETS",), "assets"),
    "branches": ("Additional branches", "الفروع الإضافية", "branches", "فرع", ("BOOKKEEPING",), "other"),
    "currencies": ("Additional currencies", "العملات الإضافية", "currencies", "عملة", ("BOOKKEEPING",), "other"),
    "cleanup": ("Backlog months to clean up", "أشهر الأعمال المتراكمة", "months", "شهر", ("CLEANUP",), "one_time"),
}

LEVELS = {"small": ("Small – low complexity", "صغير – تعقيد منخفض"),
          "medium": ("Medium – moderate complexity", "متوسط – تعقيد معتدل"),
          "large": ("Large – high complexity", "كبير – تعقيد مرتفع"),
          "enterprise": ("Enterprise – very high complexity", "كبير جدًا – تعقيد مرتفع جدًا")}

METRICS = {
    "transactions": ("Total monthly transactions", "إجمالي العمليات الشهرية"),
    "payroll": ("Employees in payroll", "موظفو مسير الرواتب"),
    "skus": ("Inventory items", "أصناف المخزون"), "warehouses": ("Warehouses", "المستودعات"),
    "branches": ("Branches", "الفروع"), "currencies": ("Currencies", "العملات"),
    "bank_accounts": ("Bank accounts", "الحسابات البنكية"), "systems": ("Systems in use", "الأنظمة المستخدمة"),
    "cost_centers": ("Cost centres", "مراكز التكلفة"),
    "production": ("Production / work in progress", "إنتاج تحت التشغيل"),
    "multi_entity": ("Multiple entities or subsidiaries", "شركات متعددة أو تابعة"),
    "intercompany": ("Intercompany reconciliations", "تسويات بين شركات المجموعة"),
    "projects": ("Project accounting", "محاسبة المشاريع"),
    "long_contracts": ("Long-term contracts", "عقود طويلة الأجل"),
    "foreign_ops": ("Operations outside the Kingdom", "عمليات خارج المملكة"),
    "imports": ("Imports", "استيراد"), "ifrs16": ("IFRS 16 leases", "عقود إيجار IFRS 16"),
    "related": ("Related-party transactions", "معاملات أطراف ذات علاقة"),
    "backlog": ("Accounting backlog", "أعمال متراكمة"),
    "data_issues": ("Problems in accounting data", "مشاكل في البيانات المحاسبية"),
}
_FACTORS = [("transactions", 200, 2), ("transactions", 500, 4), ("transactions", 1500, 7), ("transactions", 4000, 10),
            ("payroll", 10, 1), ("payroll", 50, 2), ("payroll", 150, 4), ("skus", 100, 1), ("skus", 1000, 2), ("skus", 5000, 3),
            ("warehouses", 2, 1), ("warehouses", 5, 2), ("branches", 2, 1), ("branches", 5, 3), ("branches", 10, 5),
            ("currencies", 2, 1), ("currencies", 4, 3), ("bank_accounts", 3, 1), ("bank_accounts", 8, 2), ("systems", 2, 1),
            ("cost_centers", 5, 1), ("production", 1, 3), ("multi_entity", 1, 4), ("intercompany", 1, 2), ("projects", 1, 2),
            ("long_contracts", 1, 2), ("foreign_ops", 1, 1), ("imports", 1, 1), ("ifrs16", 1, 1), ("related", 1, 1),
            ("backlog", 1, 2), ("data_issues", 1, 1)]
_LEVELS = [("small", 1, 0), ("medium", 2, 5), ("large", 3, 12), ("enterprise", 4, 20)]

# key: (type, English, Arabic, group, needed for a final quote)
SETTINGS = {
    "min_monthly_fee": ("money", "Minimum monthly fee (SAR)", "الحد الأدنى للأتعاب الشهرية (ريال)", "pricing", True),
    "vat_rate": ("pct", "VAT rate %", "نسبة ضريبة القيمة المضافة ٪", "pricing", True),
    "default_discount_pct": ("pct", "Default discount %", "نسبة الخصم الافتراضية ٪", "pricing", False),
    "max_discount_pct": ("pct", "Maximum discount %", "الحد الأعلى للخصم ٪", "pricing", False),
    "hourly_cost": ("money", "Internal cost per hour (SAR)", "التكلفة الداخلية للساعة (ريال)", "cost", False),
    "target_margin_pct": ("margin", "Target gross margin %", "هامش الربح الإجمالي المستهدف ٪", "cost", False),
    "validity_days": ("int", "Offer validity (days)", "مدة سريان العرض (يوم)", "quote", True),
    "payment_terms_ar": ("text", "Payment terms (Arabic)", "شروط الدفع (عربي)", "quote", True),
    "payment_terms_en": ("text", "Payment terms (English)", "شروط الدفع (إنجليزي)", "quote", True),
    "exclusions_ar": ("text", "Standard exclusions (Arabic)", "الاستثناءات العامة (عربي)", "quote", False),
    "exclusions_en": ("text", "Standard exclusions (English)", "الاستثناءات العامة (إنجليزي)", "quote", False),
    "assumptions_ar": ("text", "Standard assumptions (Arabic)", "الافتراضات العامة (عربي)", "quote", False),
    "assumptions_en": ("text", "Standard assumptions (English)", "الافتراضات العامة (إنجليزي)", "quote", False),
    "company_name_ar": ("line", "Company name (Arabic)", "اسم الشركة (عربي)", "company", True),
    "company_name_en": ("line", "Company name (English)", "اسم الشركة (إنجليزي)", "company", True),
    "company_cr": ("line", "Commercial registration", "السجل التجاري", "company", False),
    "company_vat": ("line", "VAT number", "الرقم الضريبي", "company", False),
    "company_address_ar": ("line", "Address (Arabic)", "العنوان (عربي)", "company", False),
    "company_address_en": ("line", "Address (English)", "العنوان (إنجليزي)", "company", False),
    "company_phone": ("line", "Phone", "الهاتف", "company", False),
    "company_email": ("line", "Email", "البريد الإلكتروني", "company", False),
}

DOC_TYPES = {
    "cr": ("Commercial registration", "السجل التجاري"), "vat_cert": ("VAT certificate", "شهادة التسجيل الضريبي"),
    "address": ("National address", "العنوان الوطني"),
    "prev_fs": ("Previous financial statements", "القوائم المالية السابقة"), "tb": ("Trial balance", "ميزان المراجعة"),
    "bank_statements": ("Bank statements", "كشوف الحسابات البنكية"), "coa": ("Chart of accounts", "دليل الحسابات"),
    "sales_samples": ("Sample sales invoices", "عينة من فواتير المبيعات"),
    "purchase_samples": ("Sample purchase invoices", "عينة من فواتير المشتريات"),
    "payroll_records": ("Payroll records", "سجلات الرواتب"), "inventory_reports": ("Inventory reports", "تقارير المخزون"),
    "other": ("Other", "أخرى"),
}


def seed(c: sqlite3.Connection) -> None:
    """Insert missing reference rows; never changes a row the firm has already edited."""
    from .security import PERMISSIONS, ROLES
    if not c.execute("SELECT 1 FROM business_activities LIMIT 1").fetchone():
        c.executemany("INSERT INTO business_activities(name_en,name_ar) VALUES (?,?)", ACTIVITIES)
    c.executemany("INSERT OR IGNORE INTO services(code,sort,name_en,name_ar,category,default_frequency,onetime_bucket) "
                  "VALUES (?,?,?,?,?,?,?)", [(s[0], i, *s[1:]) for i, s in enumerate(SERVICES)])
    # service names are not editable in the app, so wording corrections reach existing databases (issued quotes keep their snapshot)
    c.executemany("UPDATE services SET name_en=?,name_ar=? WHERE code=?", [(en, ar, code) for code, (en, ar) in SERVICE_NAMES.items()])
    c.executemany("INSERT OR IGNORE INTO pricing_drivers(code) VALUES (?)", [(d,) for d in DRIVERS])
    c.executemany("INSERT OR IGNORE INTO pricing_config(key) VALUES (?)", [(k,) for k in (*SETTINGS, "complexity_approved", "logo_path")])
    if not c.execute("SELECT 1 FROM complexity_levels LIMIT 1").fetchone():
        c.executemany("INSERT INTO complexity_factors(metric,min_value,points) VALUES (?,?,?)", _FACTORS)
        c.executemany("INSERT INTO complexity_levels(level,sort,min_score) VALUES (?,?,?)", _LEVELS)
        for k, v in (("company_name_ar", "شركة المسار الواضح للاستشارات المهنية"),
                     ("company_name_en", "Al Masar Al Wadhih Professional Consulting")):
            c.execute("UPDATE pricing_config SET value=? WHERE key=? AND value IS NULL", (v, k))
    if c.execute("SELECT 1 FROM pricing_config WHERE key='logo_path' AND value IS NULL").fetchone():
        # copied to the data folder like an uploaded logo, so a quote keeps the logo it was issued with
        (config.UPLOAD_DIR / "brand").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(config.BASE_DIR / "static" / "logo.png", config.UPLOAD_DIR / "brand" / "default.png")
        c.execute("UPDATE pricing_config SET value='brand/default.png' WHERE key='logo_path'")
    c.executemany("INSERT OR IGNORE INTO user_permissions VALUES (?,?,?)",
                  [(r, p, int(r in d[0])) for p, d in PERMISSIONS.items() for r in ROLES if r != "admin"])
