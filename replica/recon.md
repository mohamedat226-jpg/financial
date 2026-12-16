# Recon — Masar ERP (Base44 app)

Source: one screenshot supplied by the owner on 2026-12-16 (`screens/S01-dashboard.png`, 1437×917 px,
read as 1 CSS px = 1 image px — **estimate**, the device pixel ratio is not known).
The live app (app.base44.com, editor preview) was not reachable from this session, so every value below
comes from that single image. Screens not captured: anything other than the dashboard.

## Screens

| ID  | Screen | Direction | Notes |
|-----|--------|-----------|-------|
| S01 | Financial manager dashboard | RTL (Arabic) | KPI cards, date-range filter, charts (partly cut off) |

## Layout (S01)

- App shell: fixed dark sidebar on the right (RTL), 336 px wide; main column to its left.
- Top bar: 70 px high, 1 px bottom border, holds fiscal-year/city meta (right) and theme toggle + language switch (left).
- Page header: H1 + one-line subtitle (right); two date inputs "from / to" with labels above (left).
- Page padding: 40 px from the sidebar; content spans 376 → 1400 px (≈1024 px).
- KPI grid: 2 columns × 2 rows, each card 500 × 258 px, gap 21 px (≈20).
- Below: 2 white panels (charts): a narrow one (≈328 px) and a wide one (≈676 px), gap ≈20 px.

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

## States seen

Only: sidebar item default / active. Hover, focus, disabled, loading, empty and error states were **not
seen** and are specified from convention in `design/components.md`.

## Content notes

- Numbers use Western digits with thousands separators; negative shown as `10,000-` (sign trailing in RTL),
  in the same navy as positive figures (no red).
- Mixed Arabic/Latin type; the face looks like IBM Plex Sans Arabic (**estimate** — open licence, OFL).
