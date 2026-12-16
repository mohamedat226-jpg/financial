# Recon — Masar ERP (Base44 app)

Source: three screenshots supplied by the owner on 2026-12-16, read as 1 CSS px = 1 image px
(**estimate**, the device pixel ratio is not known):
`screens/S01-dashboard.png`, `screens/S01b-dashboard-sidebar-scrolled.png`, `screens/S02-journal-entry.png`
(S02 cropped to remove the Base44 editor bar; the "created by" email is redacted).
The live app (app.base44.com, editor preview) was not reachable from this session, so every value below
comes from these images. Screens not captured: lists (e.g. the journal list), forms for creating records, reports, settings, login, mobile widths.

## Screens

| ID  | Screen | Direction | Notes |
|-----|--------|-----------|-------|
| S01 | Financial manager dashboard | RTL (Arabic) | KPI cards, date-range filter, charts (partly cut off) |
| S01b | Same, sidebar scrolled | RTL | Shows the rest of the navigation |
| S02 | Journal entry detail (`/journal/:id`) | RTL | Status badge, 4 meta cards, lines table with totals, explanation textarea, attachments |

## Layout (S01)

- App shell: fixed dark sidebar on the right (RTL), 336 px wide; main column to its left.
- Top bar: 70 px high, 1 px bottom border, holds fiscal-year/city meta (right) and theme toggle + language switch (left).
- Page header: H1 + one-line subtitle (right); two date inputs "from / to" with labels above (left).
- Page padding: 40 px from the sidebar; content spans 376 → 1400 px (≈1024 px).
- KPI grid: 2 columns × 2 rows, each card 500 × 258 px, gap 21 px (≈20).
- Below: 2 white panels (charts): a narrow one (≈328 px) and a wide one (≈676 px), gap ≈20 px.

## Navigation map (sidebar, from S01/S01b/S02)

- نظرة عامة: لوحة المدير المالي
- المنتجات والتكاليف: المنتجات، تصنيفات المنتجات، تكاليف المنتجات، تحليل الربحية
- الأصول الثابتة: سجل الأصول، الإهلاك، الاستبعادات
- الرواتب: الموظفون، مسيرات الرواتب، مكافأة نهاية الخدمة، إعدادات الرواتب
- المحاسبة: شجرة الحسابات، القيود اليومية، دفتر الأستاذ العام، ميزان المراجعة، قائمة الدخل، الميزانية العمومية، ضريبة القيمة المضافة، إقرار ZATCA
- المبيعات والمشتريات: فواتير البيع، فواتير الشراء، المقبوضات والمدفوعات، العملاء، الموردون
- المخزون: (items not visible)

## Layout (S02)

- Header row: entry description as the title (right, partly cut off at the top of the capture) and a status badge (left).
- Meta row: 4 equal cards (التاريخ، المستند المرجعي، أنشئ بواسطة، المصدر), each ≈244 × 92 px, gap 16 px.
- Lines table in a panel: title, header row on a muted surface, rows 57 px high with 1 px dividers, totals row on a muted surface.
- Two panels side by side: entry explanation (textarea + primary button) and attachments (help text + outline upload button).

## Components seen

1. **Sidebar** — logo tile (white, rounded) + product name + latin sub-name in tracked caps; section group
   labels (small, muted); nav items (icon + label); active item has a lighter navy pill; a scrollbar;
   footer with "current user" label, user name and a sign-out item with icon.
2. **Top bar** — meta text; icon button (theme); text+icon button (language). Both outlined, rounded.
3. **Page header** — H1, subtitle.
4. **Date input** — label above, white field, 1 px border, rounded, calendar icon.
5. **KPI card** — warm cream gradient surface, soft border and shadow, large radius; title (top right),
   decorative gold dot pattern (top left — brand artwork, **not reused**), large figure (bottom right),
   two small label/value pairs (bottom left).
6. **Panel (chart card)** — white surface, 1 px border, large radius, title.
7. **Progress bar row** — label + amount, thick gold bar with rounded ends.
8. **Bar chart** — gold and navy bars (only the tops are visible).
9. **Status badge** (S02) — pill, blue tint (bg #eff6ff, border #bfdbfe, text #1d4ed8), label "posted".
10. **Meta card** (S02) — white, 1 px border, radius lg, label xs muted above a value md/600.
11. **Data table** (S02) — header row on #f7f6f4 with muted labels; account column = code (muted, tabular) + name;
    amounts in their own debit/credit columns, "—" for empty; totals row bold on the same muted surface.
12. **Textarea** (S02) — white, 1 px border, radius md, placeholder in muted text, resize handle.
13. **Primary button** (S02) — navy fill (#0f233d), cream label (#f9f6f1), radius md.
14. **Upload button** (S02) — outline button with an upload icon.
15. **Title icon** (S02) — gold paperclip next to a panel title.

## States seen

Sidebar item default, hover (bg #19293f, S02 "قائمة الدخل" under the pointer) and active (bg #26354a, gold icon,
S02 "القيود اليومية"). Focus, disabled, loading, empty and error states were **not seen** and are specified from
convention in `design/components.md`.

## Content notes

- Amounts in tables use two decimals (`5,000.00`); KPI figures use none.
- Numbers use Western digits with thousands separators; negative shown as `10,000-` (sign trailing in RTL),
  in the same navy as positive figures (no red).
- Mixed Arabic/Latin type; the face looks like IBM Plex Sans Arabic (**estimate** — open licence, OFL).
