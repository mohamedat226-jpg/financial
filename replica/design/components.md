# Components — Masar ERP replica

Source: `replica/recon.md` (S01, S01b, S02). States marked *(spec)* were not seen in the screenshot
and come from convention. All components are RTL-first: use logical properties (`margin-inline-start`,
`padding-inline`, `inset-inline-end`), never left/right. Icons come from Lucide (ISC licence); the
original logo and the gold dot artwork are not reused.

```
AppShell
  layout    sidebar fixed at inline-start (right in RTL), width sidebar 336; main column bg; top bar 70 high
  tokens    bg bg, sidebar bg sidebar, top-bar border-bottom 1px border
  responsive  below 1024 the sidebar becomes an off-canvas drawer opened from a menu button (spec)
  a11y      <aside aria-label> + <nav>, <header>, <main id="main">; "skip to content" link first in tab order (spec)
  used on   S01
```

```
Sidebar
  parts     brand block (logo tile 56 white radius lg + product name lg/600 + latin sub-name xs, letter-spacing 0.2em, sidebar-muted),
            divider 1px sidebar-border, scrollable nav, footer (user label xs sidebar-muted, user name md on-sidebar, sign-out item)
  tokens    bg sidebar, padding-inline 16, group gap 24
  a11y      nav list is <ul>; the scroll region keeps keyboard focus visible (scroll-into-view on focus)
  used on   S01, S02
```

```
NavGroupLabel
  tokens    font xs/500, color sidebar-muted (corrected from measured #616d7c, which failed 4.5:1), padding-inline 16, margin-block 24 8
  a11y      rendered as a heading-like <p id> referenced by aria-labelledby on its <ul>
  used on   S01
```

```
NavItem
  variants  default, active
  sizes     height 44, padding-inline 16, gap 12, icon 20
  states    default (sidebar-text, icon sidebar-icon), hover (bg sidebar-hover, measured S02),
            active (bg sidebar-active, text on-sidebar, icon accent, radius md; measured S01, S02), focus-visible (2px ring on-sidebar, offset 2) (spec),
            disabled (opacity 0.5, not focusable) (spec)
  tokens    font md/500, radius md, motion fast
  a11y      real <a href>; active item carries aria-current="page"; icon aria-hidden
  used on   S01
```

```
TopBar
  parts     meta text (sm, text-muted) at inline-start; actions (IconButton theme, Button language) at inline-end
  tokens    height header 70, padding-inline 40, bg bg, border-bottom 1px border
  used on   S01
```

```
Button
  variants  outline (seen: language switch, upload), primary (seen S02: bg primary, text on-primary), ghost (spec)
  sizes     sm 32, md 40, lg 48
  states    default (bg surface, 1px border-input, text text), hover (bg surface-warm) (spec),
            active (bg surface-warm-top) (spec), focus-visible (2px ring focus, offset 2) (spec),
            disabled (opacity 0.5, cursor not-allowed) (spec), loading (spinner replaces icon, label kept, aria-busy) (spec)
  tokens    radius md, font sm/500, gap 8, padding-inline 12
  a11y      real <button type="button">; the language switch has lang="en" on its label and announces the target language
  used on   S01, S02
```

```
IconButton
  sizes     40 × 40 square
  states    as Button
  tokens    radius md, 1px border-input, icon 18 text-muted
  a11y      aria-label required ("Dark mode" / "الوضع الداكن"); theme toggle uses aria-pressed
  used on   S01
```

```
PageHeader
  parts     H1 xl/700 text; subtitle md text-muted; actions slot (date range) at inline-end, aligned to bottom
  a11y      one <h1> per page
  used on   S01
```

```
DateField
  parts     label (xs/500 text-muted, above), input 44 high, calendar icon
  states    default (bg surface, 1px border-input), hover (border text-muted) (spec), focus-visible (2px ring focus) (spec),
            error (border danger + message xs danger below, aria-invalid, aria-describedby) (spec), disabled (bg bg, opacity 0.6) (spec)
  tokens    radius md, font md, padding-inline 12, min-width 184
  a11y      <label for>; native <input type="date">; "to" date min = "from" date; range error announced via aria-live="polite"
  used on   S01
```

```
KpiCard
  parts     title (lg/600 text) top inline-start; decorative artwork slot top inline-end (own artwork, aria-hidden);
            figure (2xl/700 text, tabular-nums) bottom inline-start; up to two Stat pairs bottom inline-end
  sizes     min-height 258, padding 32
  states    default, loading (skeleton bars in surface-warm-top, aria-busy) (spec), empty (figure "—" + text-muted note) (spec),
            error (message text, danger icon, retry Button) (spec)
  tokens    bg gradient-kpi, 1px border, radius xl, shadow md
  numbers   Western digits, thousands separators; negatives keep the figure colour text (as seen) with the sign
            rendered by Intl.NumberFormat for the locale; the currency is stated in a Stat, never by colour
  a11y      <section aria-labelledby=title>; the figure has an accessible name including the unit
  used on   S01 (×4)
```

```
Stat
  parts     label xs text-subtle, value md/600 text (tabular-nums)
  a11y      <dl><dt><dd>
  used on   S01
```

```
Panel
  parts     title lg/600 text, body
  states    default, loading (spec), empty (spec)
  tokens    bg surface, 1px border, radius xl, padding 32
  used on   S01 (×2)
```

```
ProgressRow
  parts     label sm text-muted, amount sm/600 text, bar 8 high radius full
  tokens    track bg surface-warm-top, fill accent (decorative: the amount is always shown as text)
  a11y      <div role="meter" aria-valuenow aria-valuemin aria-valuemax aria-label>
  used on   S01
```

```
BarChart
  series    accent (revenue), text (expenses); radius sm on bar tops
  a11y      colour is never the only key: legend with labels, values in a data table alternative (visually hidden or toggle)
  note      gold fill is 2.44:1 on white; bars meet WCAG 1.4.11 only because values are also given as text
  used on   S01 (partly visible)
```

```
StatusBadge
  variants  info (seen S02 "posted"); draft, void, error (spec: surface-muted/text-muted, surface-muted/text, danger tint)
  sizes     height 24, padding-inline 10, font xs/500
  tokens    bg info-bg, 1px info-border, text info, radius full
  a11y      plain text, not colour alone; if it changes live, announce via aria-live="polite"
  used on   S02
```

```
MetaCard
  parts     label xs text-muted, value md/600 text; empty value shown as "—" with aria-label "غير محدد"
  sizes     min-height 92, padding 20 24
  tokens    bg surface, 1px border, radius lg, shadow sm
  layout    4-column grid, gap 16; 2 columns below 1024; 1 below 640 (spec)
  a11y      <dl> per card or one <dl> for the row
  used on   S02 (×4)
```

```
DataTable
  parts     panel title; header row; body rows; totals row
  sizes     header 48, row 56, cell padding-inline 20
  tokens    header bg surface-muted, header text sm text-muted; body text md text; row divider 1px border;
            totals row bg surface-muted, font 600; account code text-muted tabular-nums before the name
  numbers   two decimals, tabular-nums, isolated LTR; empty amount "—"; debit and credit in separate columns;
            totals must balance (Σ debit = Σ credit) — show a danger StatusBadge if not (spec)
  states    default, row hover (bg bg) (spec), loading (skeleton rows) (spec), empty (one row, text-muted message) (spec)
  a11y      real <table> with <caption> (can be the panel title), <th scope="col">, totals in <tfoot>;
            amount columns aligned to the inline-end; empty cells read "لا يوجد" to screen readers
  used on   S02
```

```
Textarea
  sizes     min-height 96, padding 12 16, resize vertical
  states    default (bg surface, 1px border-input), focus-visible (2px ring focus) (spec), error (border danger + message) (spec),
            disabled (spec)
  tokens    radius md, font md/24, placeholder text-muted
  a11y      <label for> (visible panel title can serve via aria-labelledby); help text linked with aria-describedby
  used on   S02 (entry explanation)
```

```
FileUpload
  parts     help text sm text-muted; outline Button with upload icon; file list (spec: name, size, remove IconButton)
  states    idle, dragging (border 2px dashed accent-strong) (spec), uploading (progress + aria-busy) (spec),
            error (danger message: type/size) (spec)
  a11y      the button triggers a real <input type="file" accept="application/pdf,image/*">; drop zone is an enhancement only
  used on   S02 (attachments)
```

```
PanelTitleIcon
  tokens    icon 20, color accent (decorative, aria-hidden); never the only signal of meaning
  used on   S02
```
