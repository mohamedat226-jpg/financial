"""Pricing engine. Every rate comes from the Pricing Configuration; a missing rate is reported and leaves the totals empty.

Monthly fee = MAX(minimum, (service fees + volume charges) × complexity multiplier − discount). Compliance services and
one-time work are separate lines outside the multiplier, the discount and the minimum."""
from __future__ import annotations

from decimal import Decimal as D

from . import catalog as cat, db
from .workload import hours, in_scope, r2, s

SECTIONS = {"base": ("Base fees", "الأتعاب الأساسية"), "transactions": ("Transaction charges", "أتعاب العمليات"),
            "reconciliation": ("Reconciliation charges", "أتعاب التسويات"), "payroll": ("Payroll charges", "أتعاب الرواتب"),
            "assets": ("Inventory & fixed assets", "المخزون والأصول الثابتة"), "other": ("Other service charges", "أتعاب خدمات أخرى"),
            "compliance": ("Compliance fees", "أتعاب الامتثال الضريبي والزكوي"), "one_time": ("One-Time fees", "أتعاب لمرة واحدة")}
CORE = ("base", "transactions", "reconciliation", "payroll", "assets", "other")


def config() -> dict:
    cfg = {"settings": {r["key"]: r["value"] for r in db.q("SELECT key,value FROM pricing_config")},
           "services": {r["code"]: r for r in db.q("SELECT * FROM services ORDER BY sort")},
           "drivers": {r["code"]: {**r, "tiers": []} for r in db.q("SELECT * FROM pricing_drivers")},
           "factors": db.q("SELECT metric,min_value,points FROM complexity_factors ORDER BY metric,min_value"),
           "levels": db.q("SELECT * FROM complexity_levels ORDER BY sort")}
    for t in db.q("SELECT * FROM pricing_tiers ORDER BY driver,from_qty"):
        cfg["drivers"][t["driver"]]["tiers"].append(t)
    cfg["complexity_approved"] = db.load(cfg["settings"].pop("complexity_approved"))
    return cfg


def split_tiers(volume: D, drv: dict) -> list[tuple[D, dict]] | None:
    """[(quantity, tier)] or None when the tiers do not cover the volume. A tier covers (previous limit, its limit]."""
    out, prev = [], D(0)
    for t in drv["tiers"]:
        top = None if t["to_qty"] is None else D(t["to_qty"])
        if drv["method"] == "volume":
            if top is None or volume <= top:
                return [(volume, t)]
        else:
            part = (volume if top is None else min(volume, top)) - prev
            if part > 0:
                out.append((part, t))
            if top is None or volume <= top:
                return out
        prev = top
    return None


def compute(vol: dict, services: dict, level: str, cfg: dict, discount_pct: str | None = None, adjust: str | None = None) -> dict:
    """vol: driver -> {volume}; services: code -> {frequency}. Returns lines, totals and what is still missing."""
    st, lines, missing = cfg["settings"], [], []

    def need(en, ar):
        missing.append({"en": en, "ar": ar})

    def line(section, code, names, volume, unit_size, rate, en="", ar="", bucket=None):
        amount = None if rate is None else r2(D(volume) * D(rate) / unit_size)
        lines.append({"section": section, "code": code, "name_en": names[0], "name_ar": names[1], "volume": s(D(volume)),
                      "unit_size": unit_size, "unit_rate": rate, "amount": None if amount is None else str(amount),
                      "explain_en": en, "explain_ar": ar, "bucket": bucket})

    for code, sv in services.items():
        svc, freq = cfg["services"][code], sv["frequency"]
        names = (svc["name_en"], svc["name_ar"])
        if svc["fee"] is None:
            need(f"Fee for service: {names[0]}", f"أتعاب خدمة: {names[1]}")
        section = {"recurring": "base"}.get(svc["category"], svc["category"])
        fl = cat.FREQ_LABELS[freq]
        if freq in ("monthly", "one_time"):
            line(section, code, names, 1, 1, svc["fee"], f"{fl[0]} fee", f"أتعاب {'لمرة واحدة' if freq == 'one_time' else 'شهرية'}", svc["onetime_bucket"])
        else:
            n = cat.FREQ[freq]
            line(section, code, names, n, 12, svc["fee"], f"{fl[0]} fee: {n} per year spread over 12 months", f"أتعاب {fl[1]}ة: {n} في السنة موزعة على 12 شهرًا")
    for d, info in cat.DRIVERS.items():
        if not in_scope(d, services):
            continue
        v = vol[d]["volume"]
        if v is None:
            need(f"Volume not known: {info[0]}", f"حجم العمل غير معروف: {info[1]}")
            continue
        if D(v) == 0:
            continue
        drv = cfg["drivers"][d]
        section, bucket = info[5], "cleanup" if d == "cleanup" else None
        parts = split_tiers(D(v), drv) if drv["tiers"] else None
        if parts is None:
            why = ("the volume is above the last tier", "الحجم يتجاوز آخر شريحة") if drv["tiers"] else ("no price tier", "لا توجد شريحة سعرية")
            need(f"Price for {info[0]} ({why[0]})", f"سعر {info[1]} ({why[1]})")
            line(section, d, info, v, drv["unit_size"], None, bucket=bucket)
            continue
        for qty, t in parts:
            lo, hi = t["from_qty"], t["to_qty"]
            rng, rng_ar = (f"{lo}–{hi}", f"{lo}–{hi}") if hi is not None else (f"{lo}+", f"{lo} فأكثر")
            line(section, d, info, qty, drv["unit_size"], t["rate"], f"Tier {rng} {info[2]}; rate per {drv['unit_size']}",
                 f"الشريحة {rng_ar}؛ السعر لكل {drv['unit_size']} {info[3]}", bucket)
    order = list(SECTIONS)
    lines.sort(key=lambda x: order.index(x["section"]))

    core = [x for x in lines if x["section"] in CORE]
    lv = next(x for x in cfg["levels"] if x["level"] == level)
    if core:
        if lv["price_multiplier"] is None:
            need(f"Complexity multiplier: {cat.LEVELS[level][0]}", f"معامل التعقيد: {cat.LEVELS[level][1]}")
        if st["min_monthly_fee"] is None:
            need("Minimum monthly fee", "الحد الأدنى للأتعاب الشهرية")
        if cfg["complexity_approved"] is None:
            need("Approval of the complexity scoring rules", "اعتماد قواعد تصنيف التعقيد")
    if st["vat_rate"] is None:
        need("VAT rate", "نسبة ضريبة القيمة المضافة")
    if not lines:
        need("No service selected", "لم تُحدد أي خدمة")
    disc = D(discount_pct if discount_pct is not None else st["default_discount_pct"] or 0)
    hr = hours(vol, services, level, cfg, adjust)
    out = {"lines": lines, "missing": missing, "level": level, "discount_pct": s(disc), "multiplier": lv["price_multiplier"],
           "minimum": st["min_monthly_fee"], "vat_rate": st["vat_rate"], "hours": hr, "totals": None, "margin": None}
    if missing:
        return out
    add = lambda xs: sum((D(x["amount"]) for x in xs), D(0))
    sub = add(core)
    mult = D(lv["price_multiplier"]) if core else D(1)
    after = r2(sub * mult)
    disc_amt = r2(after * disc / 100)
    net = after - disc_amt
    floor = D(st["min_monthly_fee"]) if core else D(0)
    fee = r2(max(net, floor))
    comp = add(x for x in lines if x["section"] == "compliance")
    buckets = {b: add(x for x in lines if x["bucket"] == b) for b in cat.BUCKETS}
    one = sum(buckets.values(), D(0))
    vat = D(st["vat_rate"]) / 100
    mvat, ovat = r2((fee + comp) * vat), r2(one * vat)
    m = lambda x: str(r2(x))
    out["totals"] = {"by_section": {k: m(add(x for x in lines if x["section"] == k)) for k in SECTIONS},
                     "subtotal": m(sub), "after_multiplier": m(after), "discount": m(disc_amt), "after_discount": m(net),
                     "minimum_applied": bool(core) and floor > net, "monthly_fee": m(fee), "compliance": m(comp),
                     "monthly_net": m(fee + comp), "monthly_vat": m(mvat), "monthly_total": m(fee + comp + mvat),
                     **{f"one_time_{b}": m(x) for b, x in buckets.items()}, "one_time_net": m(one), "one_time_vat": m(ovat),
                     "one_time_total": m(one + ovat)}
    out["margin"] = _margin(fee + comp, one, hr, st)
    return out


def _margin(monthly: D, one: D, hr: dict, st: dict) -> dict:
    """Internal check of the fee against hours × hourly cost. Not part of the client's quote."""
    miss = [{"en": f"Processing time: {x['en']}", "ar": f"وقت المعالجة: {x['ar']}"} for x in hr["missing"]]
    if st["hourly_cost"] is None:
        miss.append({"en": "Internal cost per hour", "ar": "التكلفة الداخلية للساعة"})
    if st["target_margin_pct"] is None:
        miss.append({"en": "Target gross margin", "ar": "هامش الربح المستهدف"})
    if miss:
        return {"missing": miss}
    cost, target = r2(D(hr["monthly"]) * D(st["hourly_cost"])), D(st["target_margin_pct"])
    rec = r2(cost / (1 - target / 100))
    return {"missing": [], "hours": hr["monthly"], "hourly_cost": st["hourly_cost"], "cost": str(cost), "target_pct": s(target),
            "recommended_fee": str(rec), "actual_pct": None if monthly == 0 else str(r2((monthly - cost) / monthly * 100)),
            "below_target": monthly < rec, "one_time_cost": str(r2(D(hr["one_time"]) * D(st["hourly_cost"])))}
