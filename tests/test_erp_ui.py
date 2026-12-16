"""Masar ERP UI strings: every key used by erp.js exists in English and Arabic, and the two languages have the same keys."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "erp_app" / "static"
JS = "".join((STATIC / f).read_text(encoding="utf-8") for f in ("erp.js", "trade.js", "assets.js", "setup.js"))
I18N = (STATIC / "i18n.js").read_text(encoding="utf-8")


if not shutil.which("node"):
    pytest.skip("node is needed to read i18n.js", allow_module_level=True)
_KEYS = json.loads(subprocess.run(
    ["node", "-e", f"{I18N}\nconsole.log(JSON.stringify({{en: Object.keys(I18N.en), ar: Object.keys(I18N.ar)}}))"],
    capture_output=True, text=True, check=True).stdout)
EN, AR = set(_KEYS["en"]), set(_KEYS["ar"])
# keys built at run time from data values (statuses, types, roles …)
DYNAMIC = {
    "st_": ("draft", "posted"),
    "src_": ("manual", "reversal", "sales_invoice", "sales_credit", "purchase_invoice", "purchase_credit", "receipt", "payment",
             "receipt_void", "payment_void", "closing", "depreciation", "asset_disposal", "opening"),
    "role_": ("viewer", "accountant", "financial_manager", "admin"),
    "type_": ("asset", "liability", "equity", "revenue", "expense"),
    "sub_": ("cash", "receivable", "payable", "inventory", "vat_input", "vat_output", "cost_of_sales", "opening"),
    "act_": ("create", "update_draft", "post", "explanation", "attach", "delete_draft", "update", "void_request", "void_cancel", "void",
             "delete", "disposal_request", "disposal_cancel", "dispose", "depreciate"),
    "dt_": ("sales", "sales_credit", "purchase", "purchase_credit", "receipt", "payment", "receipt_void", "payment_void"),
    "new_": ("sales", "sales_credit", "purchase", "purchase_credit", "receipt", "payment"),
    "vat_": ("S", "Z", "E"), "pay_": ("paid", "partial", "unpaid"),
    "blk_": ("range", "not_ended", "already_closed", "gap", "prior_open", "draft_entries", "draft_invoices", "draft_payments",
             "pending_voids", "unbalanced", "pending_depreciation", "pending_disposals", "depreciation_due"),
    "dblk_": ("future", "locked", "not_after_last", "pending_disposals"),
    "dr_": ("requested", "posted", "cancelled"), "fa_": ("active", "disposed"), "rk_": ("cost", "accumulated"),
    "step_": ("company", "chart", "users", "opening", "assets"), "stepHelp_": ("company", "chart", "users", "opening", "assets"),
    "cl_": ("requested", "closed", "cancelled"),
    "ag_": ("current", "d1_30", "d31_60", "d61_90", "d90_plus", "unallocated", "total"),
}


def test_same_keys_in_both_languages():
    assert EN - AR == set() and AR - EN == set()


def test_every_literal_key_is_translated():
    used = set(re.findall(r"\bt[f]?\(\"([A-Za-z_]+)\"", JS))
    used |= set(re.findall(r"(?:stat|kpi|stmtSum|stmtHead|empty)\((?:\"k-[a-z]+\", )?\"([A-Za-z]+)\"", JS))
    used |= set(re.findall(r"\[\"([a-zA-Z]+)\", (?:iso|esc|t\(|j\.|`|num)", JS))            # meta cards
    used |= {k for k in re.findall(r"\"([a-zA-Z]+)\"", " ".join(re.findall(r"const NAV = \[(.*?)\];", JS, re.S))) if k not in
             {"dashboard", "accounts", "journals", "ledger", "income", "vat", "settings", "users", "grid", "tree", "book", "scale",
              "chart", "sheet", "percent", "building", "manage_users", "sales", "purchases", "payments", "suppliers", "aging",
              "receipt", "cart", "cash", "person", "truck", "clock", "closing", "lock", "assets", "box", "depreciation", "down", "setup", "check"}} | {"dashboard", "accounts", "journals", "users", "suppliers"}
    # keys picked with a ternary, e.g. t(side === "sales" ? "salesInvoices" : "purchaseInvoices")
    used |= set(re.findall(r"\bt\([^()]*?\? \"([A-Za-z]+)\" : \"[A-Za-z]+\"\)", JS))
    used |= set(re.findall(r"\bt\([^()]*?\? \"[A-Za-z]+\" : \"([A-Za-z]+)\"\)", JS))
    used |= set(re.findall(r"\"(need[A-Z][a-zA-Z]+|oneSide|unbalanced)\"", JS))
    missing = sorted(k for k in used if k not in EN and not k.endswith("_"))   # "st_" + … are checked below
    assert not missing, missing


def test_dynamic_keys_are_translated():
    missing = [p + v for p, vals in DYNAMIC.items() for v in vals if p + v not in EN]
    assert not missing, missing
