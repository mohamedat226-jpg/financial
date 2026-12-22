"""PDF (quotation, assessment) and Excel exports. Fonts are bundled so Arabic renders the same on every machine."""
from __future__ import annotations

import io
from decimal import Decimal as D
from xml.sax.saxutils import escape

import arabic_reshaper
from bidi.algorithm import get_display
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import catalog as cat, config, db
from .pricing import SECTIONS

FONT, BOLD = "NotoNaskh", "NotoNaskh-B"
pdfmetrics.registerFont(TTFont(FONT, str(config.BASE_DIR / "fonts" / "NotoNaskhArabic_400Regular.ttf")))
pdfmetrics.registerFont(TTFont(BOLD, str(config.BASE_DIR / "fonts" / "NotoNaskhArabic_700Bold.ttf")))
NAVY, ACCENT, WARM, LINE, MUTED = (colors.HexColor(x) for x in ("#0f233d", "#00da76", "#eef4f1", "#d9dde3", "#5e6978"))
W = A4[0] - 36 * mm


def money(x) -> str:
    return f"{D(x):,.2f}"


def num(x) -> str:
    return f"{D(x):,}"


class Doc:
    """Small layout helper for one language."""

    def __init__(self, lang: str):
        self.ar, self.story = lang == "ar", []

    def t(self, en, ar):
        return ar if self.ar else en

    def p(self, text, size=9.5, bold=False, color=colors.black, width=W, right=None, before=0):
        """Paragraph; Arabic is wrapped in logical order first, then shaped line by line."""
        font = BOLD if bold else FONT
        lines = []
        for para in str(text if text is not None else "—").split("\n"):
            cur = ""
            for w in para.split():
                trial = f"{cur} {w}".strip()
                if cur and pdfmetrics.stringWidth(arabic_reshaper.reshape(trial), font, size) > width - 2:
                    lines.append(cur)
                    cur = w
                else:
                    cur = trial
            lines.append(cur)
        shape = lambda s: get_display(arabic_reshaper.reshape(s), base_dir="R" if self.ar else "L")
        right = self.ar if right is None else right
        st = ParagraphStyle("p", fontName=font, fontSize=size, leading=size * 1.65, textColor=color, spaceBefore=before,
                            alignment=TA_RIGHT if right else TA_LEFT, splitLongWords=1)
        return Paragraph("<br/>".join(escape(shape(x)) for x in lines), st)

    def add(self, *a):
        self.story += a

    def h(self, en, ar):
        self.add(self.p(self.t(en, ar), 11.5, True, NAVY, before=9), Spacer(1, 3))

    def bullets(self, items):
        for i in items:
            self.add(self.p(f"• {i}", 9))

    def table(self, head, rows, widths, numeric=(), bold_rows=(), size=8.5):
        """Columns are given in reading order and mirrored for Arabic."""
        widths = [w * W for w in widths]
        data = []
        for ri, r in enumerate([head, *rows] if head else rows):
            is_head = bool(head) and ri == 0
            b = is_head or (ri - bool(head)) in bold_rows
            cells = [self.p(c, size, b, colors.white if is_head else colors.black, widths[i] - 10, right=True if i in numeric else None)
                     for i, c in enumerate(r)]
            data.append(cells[::-1] if self.ar else cells)
        st = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 5),
              ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]
        if head:
            st.append(("BACKGROUND", (0, 0), (-1, 0), NAVY))
        st += [("BACKGROUND", (0, i + bool(head)), (-1, i + bool(head)), WARM) for i in bold_rows]
        self.add(Table(data, colWidths=widths[::-1] if self.ar else widths, repeatRows=1 if head else 0, style=TableStyle(st)))


def _build(story, watermark: str | None, footer: str) -> bytes:
    buf = io.BytesIO()

    def page(c, d):
        c.saveState()
        c.setFont(FONT, 7.5)
        c.setFillColor(MUTED)
        c.drawString(18 * mm, 10 * mm, get_display(arabic_reshaper.reshape(footer)))
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, str(d.page))
        c.setFillColor(ACCENT)
        c.rect(0, A4[1] - 3 * mm, A4[0], 3 * mm, stroke=0, fill=1)
        if watermark:
            c.setFont(BOLD, 54)
            c.setFillColor(colors.Color(0.7, 0.1, 0.1, alpha=0.10))
            c.translate(A4[0] / 2, A4[1] / 2)
            c.rotate(45)
            c.drawCentredString(0, 0, get_display(arabic_reshaper.reshape(watermark)))
        c.restoreState()

    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm - 6, rightMargin=18 * mm - 6, topMargin=14 * mm, bottomMargin=18 * mm,
                      title=footer, author="").build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def _letterhead(d: Doc, co: dict, title: str):
    lang = "ar" if d.ar else "en"
    logo = config.UPLOAD_DIR / co["logo_path"] if co.get("logo_path") else None
    if logo and logo.is_file():
        w, h = ImageReader(str(logo)).getSize()
        k = min(42 * mm / w, 20 * mm / h)
        mark = Image(str(logo), w * k, h * k)
    else:
        mark = Spacer(1, 1)
    ids = [f"{d.t(en, ar)}: {co[k]}" for k, en, ar in (("company_cr", "CR", "س.ت"), ("company_vat", "VAT No.", "الرقم الضريبي")) if co.get(k)]
    contact = [co[k] for k in (f"company_address_{lang}", "company_phone", "company_email") if co.get(k)]
    name = [d.p(co.get(f"company_name_{lang}") or co.get("company_name_ar") or co.get("company_name_en"), 13, True, NAVY, W * .7)]
    name += [d.p("  |  ".join(x), 8, color=MUTED, width=W * .7) for x in (ids, contact) if x]
    row = [name, mark]
    widths = [W * .72, W * .28]
    d.add(Table([row[::-1] if d.ar else row], colWidths=widths[::-1] if d.ar else widths,
                style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (0, 0), "LEFT"), ("ALIGN", (-1, 0), (-1, 0), "RIGHT"),
                       ("LINEBELOW", (0, 0), (-1, -1), 1, ACCENT), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]),
          d.p(title, 16, True, NAVY, before=6), Spacer(1, 6))


def _quote_body(d: Doc, q: dict, items: list[dict]):
    s = db.load(q["snapshot"])
    p, co, cl = s["pricing"], s["company"], s["client"]
    t, L = p["totals"], "ar" if d.ar else "en"
    freq = lambda f: cat.FREQ_LABELS[f][d.ar]
    sar = d.t("SAR", "ريال")
    _letterhead(d, co, d.t("Quotation – Bookkeeping Services", "عرض سعر – خدمات مسك الدفاتر"))
    info = [(d.t("Client", "العميل"), cl["name"]), (d.t("Quote reference", "رقم العرض"), q["reference"]),
            (d.t("Business activity", "النشاط"), cl[f"name_{L}"]), (d.t("Date", "التاريخ"), q["quote_date"]),
            (d.t("Commercial registration", "السجل التجاري"), cl["cr_number"]), (d.t("Valid until", "سارٍ حتى"), q["valid_until"])]
    d.table(None, [[*info[i], *info[i + 1]] for i in (0, 2, 4)], [.17, .37, .20, .26])
    d.h("Scope of work", "نطاق العمل")
    rows = [[cat.SERVICE_NAMES[c][d.ar], freq(v["frequency"]), cat.RESPONSIBILITY[v["responsibility"] or "full"][d.ar], v["extra_work"] or "—"] for c, v in s["scope"].items()]
    d.table([d.t("Service", "الخدمة"), d.t("Frequency", "الدورية"), d.t("Responsibility", "المسؤولية"), d.t("Additional work", "أعمال إضافية")], rows, [.38, .14, .22, .26])
    d.h("Deliverables", "المخرجات")
    d.bullets(f"{cat.SERVICE_NAMES[c][d.ar]} ({freq(v['frequency'])})" for c, v in s["scope"].items())

    def lines(want_one_time):
        rows = []
        for i in items:
            if (i["section"] == "one_time") == want_one_time and D(i["amount"]) != 0:   # services included at no charge stay in the scope table
                vol, rate = num(i["volume"]), money(i["unit_rate"])
                if i["code"] in cat.SERVICE_NAMES and i["unit_size"] == 12:   # quarterly / annual fee spread over the year
                    vol += d.t(" a year", " سنويًا")
                elif i["unit_size"] != 1:
                    rate += d.t(" per ", " لكل ") + num(i["unit_size"])
                rows.append([i[f"name_{L}"], vol, rate, money(i["amount"])])
        return rows

    monthly, one = lines(False), lines(True)
    head = lambda amt: [d.t("Item", "البند"), d.t("Volume", "الحجم"), d.t("Unit rate", "سعر الوحدة"), amt]
    if monthly:
        d.h(f"Monthly fees ({sar})", f"الأتعاب الشهرية ({sar})")
        n = len(monthly)
        extra = []
        if D(t["subtotal"]) != D(t["after_multiplier"]):
            extra.append([d.t("Complexity adjustment", "تعديل التعقيد"), "", f"× {p['multiplier']}", money(D(t["after_multiplier"]) - D(t["subtotal"]))])
        if D(t["discount"]) > 0:
            extra.append([d.t("Discount", "الخصم"), "", f"{p['discount_pct']}%", f"({money(t['discount'])})"])
        if t["minimum_applied"]:
            extra.append([d.t("Adjustment to the minimum monthly fee", "تسوية إلى الحد الأدنى للأتعاب الشهرية"), "", "", money(D(t["monthly_fee"]) - D(t["after_discount"]))])
        extra += [[d.t("Total before VAT", "الإجمالي قبل الضريبة"), "", "", money(t["monthly_net"])],
                  [d.t("VAT", "ضريبة القيمة المضافة"), "", f"{p['vat_rate']}%", money(t["monthly_vat"])],
                  [d.t("Monthly total including VAT", "الإجمالي الشهري شامل الضريبة"), "", "", money(t["monthly_total"])]]
        d.table(head(d.t("Monthly amount", "المبلغ الشهري")), monthly + extra, [.46, .14, .2, .2], (1, 2, 3), (n + len(extra) - 3, n + len(extra) - 1))
    if one:
        d.h(f"One-time fees ({sar})", f"أتعاب لمرة واحدة ({sar})")
        n = len(one)
        d.table(head(d.t("Amount", "المبلغ")), one + [[d.t("Total before VAT", "الإجمالي قبل الضريبة"), "", "", money(t["one_time_net"])],
                [d.t("VAT", "ضريبة القيمة المضافة"), "", f"{p['vat_rate']}%", money(t["one_time_vat"])],
                [d.t("One-time total including VAT", "إجمالي المرة الواحدة شامل الضريبة"), "", "", money(t["one_time_total"])]], [.46, .14, .2, .2], (1, 2, 3), (n, n + 2))
    d.h("Total contract value", "إجمالي قيمة العقد")
    d.table(None, [[d.t(f"Contract months {q['contract_months']} × monthly total {money(q['monthly_total'])} + one-time fees {money(q['one_time_total'])}, including VAT",
                        f"مدة العقد بالأشهر {q['contract_months']} × الإجمالي الشهري {money(q['monthly_total'])} + أتعاب المرة الواحدة {money(q['one_time_total'])}، شامل الضريبة"),
                    f"{money(q['contract_total'])} {sar}"]], [.7, .3], (1,), (0,), 10)
    d.h("Payment terms", "شروط الدفع")
    d.add(d.p(q[f"payment_terms_{L}"], 9))
    d.h("Assumptions and limitations", "الافتراضات والقيود")
    vols = "، ".join(f"{cat.DRIVERS[k][1]}: {num(v)}" for k, v in s["volumes"].items()) if d.ar else ", ".join(f"{cat.DRIVERS[k][0]}: {num(v)}" for k, v in s["volumes"].items())
    items_ = [d.t(f"Fees are based on these volumes stated by the client: {vols}.", f"بُنيت الأتعاب على أحجام العمل التالية حسب إفادة العميل: {vols}.")] if vols else []
    items_ += [x for x in (s["texts"][f"assumptions_{L}"] or "").split("\n") if x.strip()]
    if q[f"notes_{L}"]:
        items_.append(q[f"notes_{L}"])
    d.bullets(items_)
    d.h("Service exclusions", "الخدمات غير المشمولة")
    out = [n[d.ar] for c, n in cat.SERVICE_NAMES.items() if c not in s["scope"]]
    d.bullets(([d.t("Not included: ", "غير مشمول: ") + d.t(", ", "، ").join(out) + "."] if out else []) + [x for x in (s["texts"][f"exclusions_{L}"] or "").split("\n") if x.strip()])
    sig = lambda who: [d.p(who, 9.5, True, NAVY, W * .45)] + [d.p(f"{x}: ______________________", 9, width=W * .45) for x in
                                                               (d.t("Name", "الاسم"), d.t("Signature", "التوقيع"), d.t("Date", "التاريخ"))]
    a, b = sig(d.t("For the firm", "عن المكتب")), sig(d.t("Client approval", "موافقة العميل"))
    d.add(Spacer(1, 10), KeepTogether([Table([[b, a] if d.ar else [a, b]], colWidths=[W / 2, W / 2])]))


def quote_pdf(q: dict, items: list[dict]) -> bytes:
    story = []
    for lang in (("ar", "en") if q["language"] == "both" else (q["language"],)):
        d = Doc(lang)
        _quote_body(d, q, items)
        story += ([PageBreak()] if story else []) + d.story
    mark = None if q["status"] in ("approved", "sent", "accepted") else ("SUPERSEDED - ملغى" if q["status"] in ("superseded", "rejected") else "DRAFT - مسودة")
    return _build(story, mark, q["reference"])


def assessment_pdf(client: dict, a: dict, company: dict, lang: str) -> bytes:
    d, r = Doc(lang), db.load(a["result"])
    L, i = lang, int(lang == "ar")
    _letterhead(d, company, d.t("Bookkeeping workload assessment", "تقييم حجم العمل المحاسبي"))
    st = {"preliminary": ("Preliminary", "أولي"), "completed": ("Completed, not reviewed", "مكتمل ولم يُراجع"), "reviewed": ("Reviewed", "تمت المراجعة")}[a["status"]][i]
    d.table(None, [[d.t("Client", "العميل"), client["name"], d.t("Version / status", "الإصدار / الحالة"), f"{a['version']} – {st}"],
                   [d.t("Complexity", "مستوى التعقيد"), f"{cat.LEVELS[a['level']][i]} ({a['score']})", d.t("Completeness / confidence", "الاكتمال / الثقة"), f"{a['completeness']}% / {a['confidence']}%"]],
            [.17, .37, .20, .26])
    d.h("Monthly volumes", "أحجام العمل الشهرية")
    d.table([d.t("Activity", "العملية"), d.t("Volume", "الحجم"), d.t("Basis", "أساس الاحتساب")],
            [[cat.DRIVERS[k][i], num(v["volume"]) if v["volume"] is not None else d.t("Not stated", "غير محدد"), (v.get("override_reason") and d.t("Reviewer: ", "المراجع: ") + v["override_reason"]) or v[f"note_{L}"] or "—"]
             for k, v in r["volumes"].items() if r["scope"][k]], [.3, .15, .55], (1,))
    d.h("Estimated hours", "ساعات العمل المقدرة")
    h = r["hours"]
    rows = [[x[L], num(x["volume"]) if x["kind"] == "volume" else (cat.FREQ_LABELS[x["volume"]][i] if x["volume"] else "—"), x["standard"] or "—", x["hours"] or d.t("Standard not set", "لم يُحدد المعيار")] for x in h["rows"]]
    d.table([d.t("Work", "العمل"), d.t("Volume / frequency", "الحجم / الدورية"), d.t("Standard (min / h)", "المعيار (دقيقة / ساعة)"), d.t("Hours", "الساعات")],
            rows + [[d.t("Monthly hours", "الساعات الشهرية") + ("" if h["complete"] else d.t(" (incomplete)", " (غير مكتملة)")), "", "", h["monthly"]]], [.4, .2, .2, .2], (2, 3), (len(rows),))
    d.h("Complexity points", "نقاط التعقيد")
    yes = d.t("Yes", "نعم")
    d.table([d.t("Factor", "العامل"), d.t("Value", "القيمة"), d.t("Points", "النقاط")],
            [[x[L], yes if x["flag"] else num(x["value"]), str(x["points"])] for x in r["complexity"]["rows"] if x["points"]] or [["—", "", "0"]], [.6, .2, .2], (1, 2))
    if r["alerts"]:
        d.h("Alerts", "الملاحظات")
        d.bullets(x[L] for x in r["alerts"])
    if r["missing"]:
        d.h("Missing information", "معلومات ناقصة")
        d.bullets(x[L] + (d.t(" (essential)", " (جوهرية)") if x["critical"] else "") for x in r["missing"])
    if a["review_note"]:
        d.h("Reviewer note", "ملاحظة المراجع")
        d.add(d.p(a["review_note"], 9))
    return _build(d.story, None if a["status"] == "reviewed" else "PRELIMINARY - أولي", f"{client['name']} - v{a['version']}")


# ------------------------------------------------------------------------------------------ Excel
_HEAD, _THIN = PatternFill("solid", fgColor="0F233D"), Border(bottom=Side(style="thin", color="D9DDE3"))


def _put(ws, r, c, v, fmt=None, bold=False, formula=False):
    cell = ws.cell(r, c)
    cell.value = v
    if isinstance(v, str) and not formula:
        cell.data_type = "s"   # user text starting with "=" must never become a formula
    if fmt:
        cell.number_format = fmt
    cell.font = Font(name="Arial", size=10, bold=bold)
    cell.border = _THIN
    return cell


def _header(ws, r, heads):
    for i, h in enumerate(heads, 1):
        c = _put(ws, r, i, h)
        c.font, c.fill, c.alignment = Font(name="Arial", size=10, bold=True, color="FFFFFF"), _HEAD, Alignment(vertical="center", wrap_text=True)


def _save(wb) -> bytes:
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def table_xlsx(title: str, heads: list[str], rows: list[list], lang: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title, ws.sheet_view.rightToLeft, ws.freeze_panes = title[:31], lang == "ar", "A2"
    _header(ws, 1, heads)
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            _put(ws, r, c, float(v) if isinstance(v, D) else v, "#,##0.00" if isinstance(v, D) else None)
    for c in range(1, len(heads) + 1):
        ws.column_dimensions[get_column_letter(c)].width = min(45, max([len(str(heads[c - 1]))] + [len(str(x[c - 1] or "")) for x in rows]) + 4)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(heads))}{max(len(rows) + 1, 1)}"
    return _save(wb)


def pricing_xlsx(client: str, p: dict, lang: str, months: int | None = None) -> bytes:
    """Pricing sheet with live formulas: volumes, rates and settings are inputs; every amount is calculated by Excel."""
    i = int(lang == "ar")
    t = lambda en, ar: ar if i else en
    wb = Workbook()
    ws = wb.active
    ws.title, ws.sheet_view.rightToLeft = t("Pricing", "التسعير"), bool(i)
    blue = "0000FF"
    _put(ws, 1, 1, t("Bookkeeping Pricing Assessment", "تقييم تسعير مسك الدفاتر") + f" – {client}", bold=True).font = Font(name="Arial", size=14, bold=True, color="0F233D")
    _put(ws, 2, 1, cat.LEVELS[p["level"]][i])
    _header(ws, 4, [t("Section", "القسم"), t("Service", "الخدمة"), t("Volume", "الحجم"), t("Rate per", "السعر لكل"), t("Unit rate", "سعر الوحدة"), t("Amount (SAR)", "المبلغ (ريال)"), t("Basis", "الأساس")])
    r, refs = 5, {}
    for x in p["lines"]:
        _put(ws, r, 1, SECTIONS[x["section"]][i])
        _put(ws, r, 2, x["name_ar" if i else "name_en"])
        for c, v, f in ((3, float(x["volume"]), "#,##0.##"), (4, x["unit_size"], "#,##0"), (5, None if x["unit_rate"] is None else float(x["unit_rate"]), "#,##0.00")):
            _put(ws, r, c, v, f).font = Font(name="Arial", size=10, color=blue)
        _put(ws, r, 6, f'=IF(E{r}="","",ROUND(C{r}*E{r}/D{r},2))', "#,##0.00", formula=True)
        _put(ws, r, 7, x["explain_ar" if i else "explain_en"])
        refs.setdefault("one" if x["section"] == "one_time" else "comp" if x["section"] == "compliance" else "core", []).append(f"F{r}")
        r += 1
    r += 1
    total = lambda k: "=SUM(" + ",".join(refs.get(k) or ["0"]) + ")"
    core = bool(refs.get("core"))
    cell, rows = {}, [
        ("sub", t("Subtotal (excluding compliance)", "المجموع الفرعي (دون خدمات الامتثال)"), total("core"), 0),
        ("mult", t("Complexity multiplier", "معامل التعقيد"), (p["multiplier"] if core else "1"), 1),
        ("disc", t("Discount %", "نسبة الخصم ٪"), p["discount_pct"], 1),
        ("min", t("Minimum monthly fee", "الحد الأدنى الشهري"), (p["minimum"] if core else "0"), 1),
        ("after", t("After complexity", "بعد معامل التعقيد"), "=ROUND({sub}*{mult},2)", 0),
        ("damt", t("Discount amount", "مبلغ الخصم"), "=ROUND({after}*{disc}/100,2)", 0),
        ("fee", t("Monthly bookkeeping fee", "أتعاب مسك الدفاتر الشهرية"), "=MAX({min},{after}-{damt})", 0),
        ("comp", t("Compliance fees", "أتعاب الامتثال"), total("comp"), 0),
        ("net", t("Monthly total before VAT", "الإجمالي الشهري قبل الضريبة"), "={fee}+{comp}", 0),
        ("vat", t("VAT rate %", "نسبة الضريبة ٪"), p["vat_rate"], 1),
        ("mvat", t("Monthly VAT", "ضريبة القيمة المضافة الشهرية"), "=ROUND({net}*{vat}/100,2)", 0),
        ("mtot", t("Monthly total including VAT", "الإجمالي الشهري شامل الضريبة"), "={net}+{mvat}", 0),
        ("one", t("One-time fees before VAT", "أتعاب المرة الواحدة قبل الضريبة"), total("one"), 0),
        ("otot", t("One-time fees including VAT", "أتعاب المرة الواحدة شاملة الضريبة"), "={one}+ROUND({one}*{vat}/100,2)", 0)]
    if months:
        rows += [("months", t("Contract months", "مدة العقد بالأشهر"), str(months), 1), ("ctot", t("Total contract value", "إجمالي قيمة العقد"), "={mtot}*{months}+{otot}", 0)]
    if p["missing"]:   # no totals while a price is missing
        _put(ws, r, 2, t("Pricing setup is incomplete – no totals", "إعداد التسعير غير مكتمل – لا توجد إجماليات"), bold=True)
        for m in p["missing"]:
            r += 1
            _put(ws, r, 2, m["ar" if i else "en"])
    else:
        for k, label, v, inp in rows:
            cell[k] = f"F{r}"
            _put(ws, r, 2, label, bold=k in ("fee", "mtot", "ctot"))
            if inp:
                _put(ws, r, 6, float(v), "#,##0.00").font = Font(name="Arial", size=10, color=blue)
            else:
                _put(ws, r, 6, v.format(**cell), "#,##0.00", bold=k in ("fee", "mtot", "ctot"), formula=True)
            r += 1
    for c, w in zip("ABCDEFG", (24, 42, 12, 12, 14, 16, 55)):
        ws.column_dimensions[c].width = w
    ws.freeze_panes = "A5"
    return _save(wb)
