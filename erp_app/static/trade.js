/* Masar ERP – sales and purchases screens. Loaded after erp.js and uses its helpers.
   Routes: #/sales, #/purchases, #/inv/new?type=…[&orig=…], #/inv/{id}[/edit], #/payments[?kind=…], #/pay/new?kind=…,
   #/pay/{id}[/edit], #/customers, #/suppliers, #/party/{id}, #/aging[?kind=…]
   Amounts shown while typing are a preview; the server recomputes every line, total and journal on save and posting. */
"use strict";

const DOC_PREFIX = { sales: "SI", sales_credit: "SC", purchase: "PI", purchase_credit: "PC", receipt: "RV", payment: "PV" };
const VAT_RATE = { S: 0.15, Z: 0, E: 0 };
const BLOCKED_SUBS = ["cash", "receivable", "payable", "vat_input", "vat_output"];
const docRef = (type, n) => (n ? `<span class="num">${DOC_PREFIX[type]}-${String(n).padStart(6, "0")}</span>` : `<span class="muted">${t("noNumberYet")}</span>`);
const partyName = (p) => (S.lang === "ar" ? p.party_name_ar || p.name_ar || p.party_name || p.name : p.party_name || p.name || p.party_name_ar || p.name_ar);
const query = () => new URLSearchParams(location.hash.split("?")[1] || "");
const round2 = (v) => Math.round((v + Number.EPSILON) * 100) / 100;
const payState = (inv) => (inv.status !== "posted" || inv.doc_type.endsWith("_credit") ? ""
  : `<span class="badge ${inv.outstanding <= 0.005 ? "" : "draft"}">${t(inv.outstanding <= 0.005 ? "pay_paid" : inv.outstanding < inv.total ? "pay_partial" : "pay_unpaid")}</span>`);
const voidBadge = (p) => (p.voided ? ` <span class="badge danger">${t("voided")}</span>` : p.void_requested ? ` <span class="badge draft">${t("voidRequested")}</span>` : "");
const notFatoora = () => `<p class="note" role="note">${t("notFatoora")}</p>`;
const histTable = (hist) => `<section class="panel table-panel"><table class="table"><caption><h2>${t("history")}</h2></caption>
  <thead><tr><th scope="col">${t("when")}</th><th scope="col">${t("user")}</th><th scope="col">${t("action")}</th></tr></thead>
  <tbody>${hist.map((h) => `<tr><td>${iso(h.ts.slice(0, 16).replace("T", " "))}</td><td>${esc(h.user)}</td><td>${t("act_" + h.action)}</td></tr>`).join("")}</tbody></table></section>`;

async function routeTrade(section, p, main) {
  if (section === "sales" || section === "purchases") return viewInvoices(main, section === "sales" ? "sales" : "purchase");
  if (section === "inv") {
    if (p[1] === "new") return viewInvoiceForm(main, null);
    if (p[2] === "edit") return viewInvoiceForm(main, +p[1]);
    return viewInvoice(main, +p[1]);
  }
  if (section === "payments") return viewPayments(main);
  if (section === "pay") {
    if (p[1] === "new") return viewPaymentForm(main, null);
    if (p[2] === "edit") return viewPaymentForm(main, +p[1]);
    return viewPayment(main, +p[1]);
  }
  if (section === "customers" || section === "suppliers") return viewParties(main, section === "customers" ? "customer" : "supplier");
  if (section === "party") return viewParty(main, +p[1]);
  if (section === "aging") return viewAging(main);
  return false;
}

/* --------------------------------------------------------------------------------------- invoice lists */
async function viewInvoices(main, side) {
  const st = query().get("status") || "";
  const list = await api("GET", `/api/invoices?side=${side}${st ? "&status=" + st : ""}`);
  const base = side === "sales" ? "#/sales" : "#/purchases";
  main.innerHTML = `${head(t(side === "sales" ? "salesInvoices" : "purchaseInvoices"), t(side === "sales" ? "salesSub" : "purchasesSub"),
      S.user.permissions.edit ? `<a class="btn primary" href="#/inv/new?type=${side}">${icon("plus")}${t(side === "sales" ? "newSalesInvoice" : "newPurchaseInvoice")}</a>` : "")}
    <div class="filters" role="group" aria-label="${esc(t("status"))}">${["", "draft", "posted"].map((s) =>
      `<a class="chip" href="${base}${s ? "?status=" + s : ""}" ${s === st ? 'aria-current="true"' : ""}>${t(s ? "st_" + s : "all")}</a>`).join("")}</div>
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t(side === "sales" ? "salesInvoices" : "purchaseInvoices")}</caption>
      <thead><tr><th scope="col">${t("number")}</th><th scope="col">${t("docType")}</th><th scope="col">${t("date")}</th><th scope="col">${t(side === "sales" ? "customer" : "supplier")}</th>
      ${side === "purchase" ? `<th scope="col">${t("supplierRef")}</th>` : ""}<th scope="col">${t("dueDate")}</th>
      <th scope="col" class="amt">${t("total")}</th><th scope="col" class="amt">${t("outstanding")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${list.length ? list.map((i) => `<tr><td><a href="#/inv/${i.id}">${docRef(i.doc_type, i.number)}</a></td><td>${t("dt_" + i.doc_type)}</td>
        <td>${iso(i.date)}</td><td dir="auto">${esc(partyName(i))}</td>${side === "purchase" ? `<td dir="auto">${esc(i.supplier_ref || "")}</td>` : ""}
        <td>${i.doc_type.endsWith("_credit") ? dash() : iso(i.due_date)}</td><td class="amt">${num(i.total)}</td>
        <td class="amt">${i.status === "posted" && !i.doc_type.endsWith("_credit") ? num(i.outstanding) : dash()}</td><td>${badge(i.status)} ${payState(i)}</td></tr>`).join("")
        : `<tr><td colspan="9" class="empty">${t("noDocuments")}</td></tr>`}</tbody></table></section>`;
}

/* --------------------------------------------------------------------------------------- invoice form */
async function viewInvoiceForm(main, iid) {
  const inv = iid ? await api("GET", `/api/invoices/${iid}`) : null;
  if (inv && inv.status !== "draft") { location.hash = `#/inv/${iid}`; return; }
  const type = inv ? inv.doc_type : query().get("type") || "sales";
  const isSales = type.startsWith("sales"), isCredit = type.endsWith("_credit");
  const origId = inv ? inv.original_id : +query().get("orig") || null;
  const orig = isCredit && origId ? await api("GET", `/api/invoices/${origId}`) : null;
  if (isCredit && !orig) { main.innerHTML = `<p class="err" role="alert">${t("creditNeedsInvoice")}</p>`; return; }
  const [accts, parties] = await Promise.all([loadAccounts(true), api("GET", `/api/parties/${isSales ? "customer" : "supplier"}`)]);
  const usable = accts.filter((a) => ((isSales ? a.type === "revenue" : a.type === "expense" || a.type === "asset") && !BLOCKED_SUBS.includes(a.subtype))
    || (!isCredit && a.subtype === "opening"));    // an opening invoice: a balance brought forward from earlier books
  const openingAcct = !inv && query().get("opening") ? accts.find((a) => a.subtype === "opening") : null;
  const back = isSales ? "#/sales" : "#/purchases";
  if (!usable.length || (!parties.length && !orig)) {
    main.innerHTML = `${head(t("dt_" + type))}<section class="panel"><p class="empty">${t(!usable.length ? "noAccounts" : isSales ? "noCustomers" : "noSuppliers")}</p>
      <a class="btn" href="${!usable.length ? "#/accounts" : isSales ? "#/customers" : "#/suppliers"}">${t(!usable.length ? "accounts" : isSales ? "customers" : "suppliers")}</a></section>`;
    return;
  }
  const lines = inv ? inv.lines.map((l) => ({ ...l }))
    : openingAcct ? [{ quantity: 1, vat_category: "E", account_code: openingAcct.code, description: t("openingBalanceLine") }] : [{ quantity: 1, vat_category: "S" }];
  const partyId = inv ? inv.party_id : orig ? orig.party_id : "";
  const aopts = (sel) => `<option value="">${t("choose")}</option>` + usable.map((a) => `<option value="${esc(a.code)}" ${a.code === sel ? "selected" : ""}>${esc(a.code)} · ${esc(acctName(a))}</option>`).join("");
  const copts = (sel) => ["S", "Z", "E"].map((c) => `<option value="${c}" ${c === (sel || "S") ? "selected" : ""}>${t("vat_" + c)}</option>`).join("");
  const row = (l, i) => `<tr data-i="${i}">
    <td><input aria-label="${esc(t("description"))} ${i + 1}" data-k="description" required maxlength="300" dir="auto" value="${esc(l.description || "")}"></td>
    <td class="amt"><input aria-label="${esc(t("quantity"))} ${i + 1}" data-k="quantity" type="number" min="0" step="any" inputmode="decimal" value="${esc(l.quantity ?? "")}"></td>
    <td class="amt"><input aria-label="${esc(t("unitPrice"))} ${i + 1}" data-k="unit_price" type="number" min="0" step="0.01" inputmode="decimal" value="${esc(l.unit_price ?? "")}"></td>
    <td><select aria-label="${esc(t("account"))} ${i + 1}" data-k="account_code" required>${aopts(l.account_code)}</select></td>
    <td><select aria-label="${esc(t("vatCategory"))} ${i + 1}" data-k="vat_category">${copts(l.vat_category)}</select></td>
    <td class="amt" data-net></td><td class="amt" data-vat></td>
    <td><button type="button" class="icon-btn" data-rm="${i}" aria-label="${esc(t("removeLine"))} ${i + 1}">${icon("x")}</button></td></tr>`;
  main.innerHTML = `<p><a href="${iid ? "#/inv/" + iid : orig ? "#/inv/" + orig.id : back}">← ${t("cancel")}</a></p>
    ${head(t(iid ? "editDraft" : "new_" + type), orig ? `${t("againstInvoice")} ${docRef(orig.doc_type, orig.number)} · ${t("outstanding")} ${num(orig.outstanding)}` : t("invoiceFormSub"))}
    ${openingAcct ? `<p class="note" role="note">${t("openingInvoiceNote")}</p>` : ""}
    <form id="iForm" novalidate>
      <div class="form-grid">
        <div class="field span2"><label for="ifParty">${t(isSales ? "customer" : "supplier")}</label>
          <select id="ifParty" required ${orig ? "disabled" : ""}><option value="">${t("chooseParty")}</option>${(orig ? [{ id: orig.party_id, name: orig.party_name, name_ar: orig.party_name_ar, active: 1 }] : parties)
            .filter((p) => p.active || p.id === partyId).map((p) => `<option value="${p.id}" ${p.id === partyId ? "selected" : ""}>${esc(partyName(p))}</option>`).join("")}</select></div>
        <div class="field"><label for="ifDate">${t("date")}</label><input id="ifDate" type="date" required value="${esc(inv ? inv.date : today())}" ${orig ? `min="${esc(orig.date)}"` : ""}></div>
        ${isCredit ? "" : `<div class="field"><label for="ifDue">${t("dueDate")}</label><input id="ifDue" type="date" value="${esc(inv ? inv.due_date : "")}"></div>`}
        ${isSales ? "" : `<div class="field"><label for="ifRef">${t(isCredit ? "supplierCreditRef" : "supplierRef")}</label><input id="ifRef" required maxlength="100" dir="ltr" value="${esc(inv ? inv.supplier_ref || "" : "")}"></div>`}
        <div class="field span2"><label for="ifNotes">${t("notes")}</label><input id="ifNotes" maxlength="2000" dir="auto" value="${esc(inv ? inv.notes || "" : "")}"></div>
      </div>
      <section class="panel table-panel"><table class="table edit wide"><caption><h2>${t("items")}</h2></caption>
        <thead><tr><th scope="col">${t("description")}</th><th scope="col" class="amt">${t("quantity")}</th><th scope="col" class="amt">${t("unitPrice")}</th>
          <th scope="col">${t("account")}</th><th scope="col">${t("vatCategory")}</th><th scope="col" class="amt">${t("net")}</th><th scope="col" class="amt">${t("vat")}</th><th><span class="sr-only">${t("removeLine")}</span></th></tr></thead>
        <tbody id="ifLines"></tbody>
        <tfoot><tr><td colspan="5"><button type="button" class="btn" id="ifAdd">${icon("plus")}${t("addLine")}</button></td><td class="amt" id="ifNet"></td><td class="amt" id="ifVat"></td><td></td></tr>
          <tr class="grand"><th scope="row" colspan="5">${t("totalInclVat")}</th><td class="amt" colspan="2" id="ifTotal"></td><td></td></tr></tfoot></table></section>
      <p class="help">${t("vatHelp")}</p>
      <p class="err" id="ifErr" role="alert" hidden></p>
      <div class="actions"><button class="btn primary" type="submit">${t("saveDraft")}</button></div>
    </form>`;
  const read = () => $$("#ifLines tr").forEach((tr) => {
    const l = lines[+tr.dataset.i];
    $$("[data-k]", tr).forEach((el) => { l[el.dataset.k] = el.dataset.k === "quantity" || el.dataset.k === "unit_price" ? (el.value === "" ? null : +el.value) : el.value; });
  });
  const totals = () => {
    read();
    let n = 0, v = 0;
    $$("#ifLines tr").forEach((tr) => {
      const l = lines[+tr.dataset.i], net = round2((+l.quantity || 0) * (+l.unit_price || 0)), vat = round2(net * VAT_RATE[l.vat_category || "S"]);
      n += net; v += vat; $("[data-net]", tr).innerHTML = num(net); $("[data-vat]", tr).innerHTML = num(vat);
    });
    $("#ifNet").innerHTML = num(n); $("#ifVat").innerHTML = num(v); $("#ifTotal").innerHTML = num(round2(n + v));
  };
  const draw = () => {
    $("#ifLines").innerHTML = lines.map(row).join("");
    $$("#ifLines input, #ifLines select").forEach((el) => el.addEventListener("input", totals));
    $$("[data-rm]").forEach((b) => b.addEventListener("click", () => { read(); if (lines.length > 1) { lines.splice(+b.dataset.rm, 1); draw(); } }));
    totals();
  };
  draw();
  $("#ifAdd").addEventListener("click", () => { read(); lines.push({ quantity: 1, vat_category: "S" }); draw(); $$("#ifLines [data-k=description]").pop().focus(); });
  $("#iForm").addEventListener("submit", async (e) => {
    e.preventDefault(); read();
    const err = $("#ifErr"); err.hidden = true;
    const body = { doc_type: type, party_id: +$("#ifParty").value || 0, date: $("#ifDate").value, due_date: $("#ifDue") ? $("#ifDue").value || null : null,
      supplier_ref: $("#ifRef") ? $("#ifRef").value : null, original_id: orig ? orig.id : null, notes: $("#ifNotes").value || null,
      lines: lines.map((l) => ({ description: l.description || "", quantity: +l.quantity || 0, unit_price: +l.unit_price || 0, account_code: l.account_code || "", vat_category: l.vat_category || "S" })) };
    try {
      const r = await api(iid ? "PUT" : "POST", iid ? `/api/invoices/${iid}` : "/api/invoices", body);
      toast(t("draftSaved")); location.hash = `#/inv/${r.id}`;
    } catch (ex) { err.textContent = ex.message; err.hidden = false; err.focus?.(); }
  });
}

/* ------------------------------------------------------------------------------------- invoice detail */
async function viewInvoice(main, iid) {
  const [inv, hist] = await Promise.all([api("GET", `/api/invoices/${iid}`), api("GET", `/api/invoices/${iid}/history`)]);
  const can = S.user.permissions, isPreparer = inv.preparers.includes(S.user.username);
  const isSales = inv.doc_type.startsWith("sales"), isCredit = inv.doc_type.endsWith("_credit");
  const canPost = inv.status === "draft" && can.post && !isPreparer;
  const canCredit = inv.status === "posted" && !isCredit && can.edit && inv.outstanding > 0.005;
  const meta = [[isSales ? "customer" : "supplier", `<a href="#/party/${inv.party_id}" dir="auto">${esc(partyName(inv))}</a>`],
    ["date", iso(inv.date)]];
  if (!isCredit) meta.push(["dueDate", iso(inv.due_date)]);
  if (inv.party_vat) meta.push(["vatNumber", iso(inv.party_vat)]);
  if (inv.supplier_ref) meta.push([isCredit ? "supplierCreditRef" : "supplierRef", esc(inv.supplier_ref)]);
  meta.push(["createdBy", esc(inv.created_by)]);
  if (inv.status === "posted") meta.push(["postedBy", `${esc(inv.posted_by)} · ${iso((inv.posted_at || "").slice(0, 10))}`],
    ["journalEntry", `<a href="#/journals/${inv.journal_id}">${num(inv.journal_number, 0)}</a>`]);
  main.innerHTML = `<p><a href="${isSales ? "#/sales" : "#/purchases"}">← ${t(isSales ? "salesInvoices" : "purchaseInvoices")}</a></p>
    <div class="head"><div><p class="sub">${t("dt_" + inv.doc_type)}</p><h1>${docRef(inv.doc_type, inv.number)}</h1></div>
      <div class="actions">${badge(inv.status)} ${payState(inv)}
        ${inv.status === "draft" && can.edit ? `<a class="btn" href="#/inv/${inv.id}/edit">${t("editDraft")}</a><button class="btn" type="button" id="delBtn">${t("deleteDraft")}</button>` : ""}
        ${canPost ? `<button class="btn primary" type="button" id="postBtn">${t("post")}</button>` : ""}
        ${canCredit ? `<a class="btn" href="#/inv/new?type=${inv.doc_type}_credit&orig=${inv.id}">${t("issueCredit")}</a>` : ""}
        <button class="btn" type="button" data-print aria-label="${esc(t("print"))}" title="${esc(t("print"))}">${icon("print")}</button></div></div>
    ${inv.status === "draft" && can.post && isPreparer ? `<p class="note" role="note">${t("sodNote")}</p>` : ""}
    ${inv.original ? `<p class="note">${t("againstInvoice")} <a href="#/inv/${inv.original.id}">${docRef(inv.original.doc_type, inv.original.number)}</a></p>` : ""}
    ${notFatoora()}
    <dl class="meta">${meta.map(([k, v]) => `<div class="meta-card"><dt>${t(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>
    <section class="panel table-panel"><table class="table"><caption><h2>${t("items")}</h2></caption>
      <thead><tr><th scope="col">${t("description")}</th><th scope="col" class="amt">${t("quantity")}</th><th scope="col" class="amt">${t("unitPrice")}</th>
        <th scope="col">${t("account")}</th><th scope="col">${t("vatCategory")}</th><th scope="col" class="amt">${t("net")}</th><th scope="col" class="amt">${t("vat")}</th></tr></thead>
      <tbody>${inv.lines.map((l) => `<tr><td dir="auto">${esc(l.description)}</td><td class="amt">${num(l.quantity, l.quantity % 1 ? 2 : 0)}</td><td class="amt">${num(l.unit_price)}</td>
        <td><span class="code">${iso(l.account_code)}</span> ${esc(acctName(l))}</td><td>${t("vat_" + l.vat_category)}</td><td class="amt">${num(l.net)}</td><td class="amt">${num(l.vat)}</td></tr>`).join("")}</tbody>
      <tfoot><tr class="sum"><th scope="row" colspan="5">${t("subtotal")}</th><td class="amt">${num(inv.subtotal)}</td><td class="amt">${num(inv.vat)}</td></tr>
        <tr class="grand"><th scope="row" colspan="5">${t("totalInclVat")}</th><td class="amt" colspan="2">${num(inv.total)}</td></tr>
        ${inv.status === "posted" && !isCredit ? `<tr class="sum"><th scope="row" colspan="5">${t("outstanding")}</th><td class="amt" colspan="2">${num(inv.outstanding)}</td></tr>` : ""}</tfoot></table></section>
    ${inv.notes ? `<section class="panel"><h2>${t("notes")}</h2><p dir="auto">${esc(inv.notes)}</p></section>` : ""}
    ${!isCredit && (inv.credit_notes.length || inv.allocations.length) ? `<section class="panel table-panel"><table class="table"><caption><h2>${t("settlements")}</h2></caption>
      <thead><tr><th scope="col">${t("document")}</th><th scope="col">${t("date")}</th><th scope="col" class="amt">${t("amount")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${inv.credit_notes.map((c) => `<tr><td><a href="#/inv/${c.id}">${docRef(inv.doc_type + "_credit", c.number)}</a></td><td>${iso(c.date)}</td><td class="amt">${num(c.total)}</td><td>${badge(c.status)}</td></tr>`).join("")}
        ${inv.allocations.map((a) => `<tr><td><a href="#/pay/${a.payment_id}">${docRef(a.kind, a.number)}</a></td><td>${iso(a.date)}</td><td class="amt">${num(a.amount)}</td><td>${badge(a.status)}${voidBadge(a)}</td></tr>`).join("")}</tbody></table></section>` : ""}
    ${histTable(hist)}`;
  bindPrint();
  const post = $("#postBtn");
  if (post) post.addEventListener("click", wrap(async () => { if (!confirm(t("postDocConfirm"))) return; await api("POST", `/api/invoices/${iid}/post`); toast(t("docPosted")); route(); }));
  const del = $("#delBtn");
  if (del) del.addEventListener("click", wrap(async () => { if (!confirm(t("deleteConfirm"))) return; await api("DELETE", `/api/invoices/${iid}`); toast(t("draftDeleted")); location.hash = isSales ? "#/sales" : "#/purchases"; }));
}

/* ------------------------------------------------------------------------------- receipts and payments */
async function viewPayments(main) {
  const kind = query().get("kind") || "";
  const list = await api("GET", "/api/payments" + (kind ? `?kind=${kind}` : ""));
  const can = S.user.permissions.edit;
  main.innerHTML = `${head(t("receiptsPayments"), t("paymentsSub"), can ? `<div class="actions"><a class="btn primary" href="#/pay/new?kind=receipt">${icon("plus")}${t("new_receipt")}</a>
      <a class="btn" href="#/pay/new?kind=payment">${icon("plus")}${t("new_payment")}</a></div>` : "")}
    <div class="filters" role="group" aria-label="${esc(t("docType"))}">${["", "receipt", "payment"].map((k) =>
      `<a class="chip" href="#/payments${k ? "?kind=" + k : ""}" ${k === kind ? 'aria-current="true"' : ""}>${t(k ? "dt_" + k : "all")}</a>`).join("")}</div>
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t("receiptsPayments")}</caption>
      <thead><tr><th scope="col">${t("number")}</th><th scope="col">${t("docType")}</th><th scope="col">${t("date")}</th><th scope="col">${t("party")}</th>
      <th scope="col">${t("reference")}</th><th scope="col" class="amt">${t("amount")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${list.length ? list.map((p) => `<tr><td><a href="#/pay/${p.id}">${docRef(p.kind, p.number)}</a></td><td>${t("dt_" + p.kind)}</td><td>${iso(p.date)}</td>
        <td dir="auto">${esc(partyName(p))}</td><td dir="auto">${p.reference ? esc(p.reference) : dash()}</td><td class="amt">${num(p.amount)}</td><td>${badge(p.status)}${voidBadge(p)}</td></tr>`).join("")
        : `<tr><td colspan="7" class="empty">${t("noDocuments")}</td></tr>`}</tbody></table></section>`;
}

async function viewPaymentForm(main, pid) {
  const pm = pid ? await api("GET", `/api/payments/${pid}`) : null;
  if (pm && pm.status !== "draft") { location.hash = `#/pay/${pid}`; return; }
  const kind = pm ? pm.kind : query().get("kind") === "payment" ? "payment" : "receipt";
  const pkind = kind === "receipt" ? "customer" : "supplier";
  const [accts, parties] = await Promise.all([loadAccounts(true), api("GET", `/api/parties/${pkind}`)]);
  const cash = accts.filter((a) => a.subtype === "cash");
  if (!cash.length || !parties.length) {
    main.innerHTML = `${head(t("new_" + kind))}<section class="panel"><p class="empty">${t(!cash.length ? "noCashAccount" : pkind === "customer" ? "noCustomers" : "noSuppliers")}</p>
      <a class="btn" href="${!cash.length ? "#/accounts" : "#/" + pkind + "s"}">${t(!cash.length ? "accounts" : pkind + "s")}</a></section>`;
    return;
  }
  const preset = +query().get("party") || null;
  const alloc = {};
  (pm ? pm.allocations : []).forEach((a) => { alloc[a.invoice_id] = a.amount; });
  main.innerHTML = `<p><a href="${pid ? "#/pay/" + pid : "#/payments"}">← ${t("cancel")}</a></p>
    ${head(t(pid ? "editDraft" : "new_" + kind), t(kind === "receipt" ? "receiptFormSub" : "paymentFormSub"))}
    <form id="pForm" novalidate>
      <div class="form-grid">
        <div class="field span2"><label for="pfParty">${t(pkind)}</label><select id="pfParty" required><option value="">${t("chooseParty")}</option>
          ${parties.filter((p) => p.active || (pm && p.id === pm.party_id)).map((p) => `<option value="${p.id}" ${p.id === (pm ? pm.party_id : preset) ? "selected" : ""}>${esc(partyName(p))}</option>`).join("")}</select></div>
        <div class="field"><label for="pfDate">${t("date")}</label><input id="pfDate" type="date" required value="${esc(pm ? pm.date : today())}"></div>
        <div class="field"><label for="pfAmt">${t("amount")}</label><input id="pfAmt" type="number" min="0.01" step="0.01" inputmode="decimal" required value="${esc(pm ? pm.amount : "")}"></div>
        <div class="field span2"><label for="pfCash">${t("cashAccount")}</label><select id="pfCash" required>${cash.map((a) => `<option value="${esc(a.code)}" ${pm && a.code === pm.cash_account ? "selected" : ""}>${esc(a.code)} · ${esc(acctName(a))}</option>`).join("")}</select></div>
        <div class="field"><label for="pfRef">${t("reference")}</label><input id="pfRef" maxlength="100" dir="auto" value="${esc(pm ? pm.reference || "" : "")}"></div>
        <div class="field"><label for="pfNotes">${t("notes")}</label><input id="pfNotes" maxlength="2000" dir="auto" value="${esc(pm ? pm.notes || "" : "")}"></div>
      </div>
      <section class="panel table-panel"><table class="table edit"><caption><h2>${t("allocations")}</h2></caption>
        <thead><tr><th scope="col">${t("invoice")}</th><th scope="col">${t("date")}</th><th scope="col">${t("dueDate")}</th><th scope="col" class="amt">${t("outstanding")}</th><th scope="col" class="amt">${t("allocate")}</th></tr></thead>
        <tbody id="pfOpen"></tbody>
        <tfoot><tr><td colspan="3"><button type="button" class="btn" id="pfAuto">${t("autoAllocate")}</button></td><th scope="row">${t("unallocated")}</th><td class="amt" id="pfLeft" aria-live="polite"></td></tr></tfoot></table></section>
      <p class="help">${t("allocHelp")}</p>
      <p class="err" id="pfErr" role="alert" hidden></p>
      <div class="actions"><button class="btn primary" type="submit">${t("saveDraft")}</button></div>
    </form>`;
  let open = [];
  const left = () => {
    const used = $$("#pfOpen [data-inv]").reduce((s, el) => s + (+el.value || 0), 0);
    const rest = round2((+$("#pfAmt").value || 0) - used);
    $("#pfLeft").innerHTML = rest < -0.005 ? `<span class="badge danger">${t("overAllocated")}</span> ${num(rest)}` : num(rest);
  };
  const loadOpen = async () => {
    const party = +$("#pfParty").value;
    open = party ? await api("GET", `/api/invoices/open?party_id=${party}`) : [];
    // a draft being edited keeps its own allocations on the list even if the invoice is no longer open
    if (pm && party === pm.party_id) pm.allocations.forEach((a) => { if (!open.some((o) => o.id === a.invoice_id)) open.push({ id: a.invoice_id, doc_type: a.doc_type, number: a.number, date: a.date, due_date: "", outstanding: 0 }); });
    open.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.id - b.id));
    $("#pfOpen").innerHTML = open.length ? open.map((o) => `<tr><td><a href="#/inv/${o.id}">${docRef(o.doc_type, o.number)}</a></td><td>${iso(o.date)}</td><td>${o.due_date ? iso(o.due_date) : dash()}</td>
      <td class="amt">${num(o.outstanding)}</td><td class="amt"><input type="number" min="0" step="0.01" inputmode="decimal" data-inv="${o.id}" aria-label="${esc(t("allocate"))} ${esc(DOC_PREFIX[o.doc_type])}-${esc(o.number)}" value="${alloc[o.id] ?? ""}"></td></tr>`).join("")
      : `<tr><td colspan="5" class="empty">${t("noOpenInvoices")}</td></tr>`;
    $$("#pfOpen [data-inv]").forEach((el) => el.addEventListener("input", () => { alloc[el.dataset.inv] = el.value; left(); }));
    left();
  };
  $("#pfParty").addEventListener("change", wrap(async () => { Object.keys(alloc).forEach((k) => delete alloc[k]); await loadOpen(); }));
  $("#pfAmt").addEventListener("input", left);
  $("#pfAuto").addEventListener("click", () => {   // oldest invoice first, never more than its outstanding amount
    let rest = +$("#pfAmt").value || 0;
    open.forEach((o) => { const a = round2(Math.max(0, Math.min(rest, o.outstanding))); rest = round2(rest - a); alloc[o.id] = a || ""; const el = $(`#pfOpen [data-inv="${o.id}"]`); if (el) el.value = a || ""; });
    left();
  });
  await loadOpen();
  $("#pForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#pfErr"); err.hidden = true;
    const body = { kind, party_id: +$("#pfParty").value || 0, date: $("#pfDate").value, amount: +$("#pfAmt").value || 0, cash_account: $("#pfCash").value,
      reference: $("#pfRef").value || null, notes: $("#pfNotes").value || null,
      allocations: $$("#pfOpen [data-inv]").filter((el) => +el.value > 0).map((el) => ({ invoice_id: +el.dataset.inv, amount: +el.value })) };
    try {
      const r = await api(pid ? "PUT" : "POST", pid ? `/api/payments/${pid}` : "/api/payments", body);
      toast(t("draftSaved")); location.hash = `#/pay/${r.id}`;
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

async function viewPayment(main, pid) {
  const [pm, hist] = await Promise.all([api("GET", `/api/payments/${pid}`), api("GET", `/api/payments/${pid}/history`)]);
  const can = S.user.permissions, isPreparer = pm.preparers.includes(S.user.username);
  const canPost = pm.status === "draft" && can.post && !isPreparer;
  const canRequestVoid = pm.status === "posted" && !pm.voided && !pm.void_requested && can.edit;
  const isVoidRequester = pm.void_requested && pm.void_requested_by === S.user.username;
  const canApproveVoid = pm.void_requested && can.post && !isVoidRequester;
  const meta = [[pm.kind === "receipt" ? "customer" : "supplier", `<a href="#/party/${pm.party_id}" dir="auto">${esc(partyName(pm))}</a>`], ["date", iso(pm.date)],
    ["cashAccount", `${iso(pm.cash_account)} ${esc(S.lang === "ar" ? pm.cash_name_ar : pm.cash_name)}`], ["reference", pm.reference ? esc(pm.reference) : dash()],
    ["createdBy", esc(pm.created_by)]];
  if (pm.status === "posted") meta.push(["postedBy", `${esc(pm.posted_by)} · ${iso((pm.posted_at || "").slice(0, 10))}`],
    ["journalEntry", `<a href="#/journals/${pm.journal_id}">${num(pm.journal_number, 0)}</a>`]);
  if (pm.voided) meta.push(["voidedBy", `${esc(pm.voided_by)} · ${iso((pm.voided_at || "").slice(0, 10))}`],
    ["voidEntry", `<a href="#/journals/${pm.void_journal_id}">${num(pm.void_journal_number, 0)}</a>`]);
  main.innerHTML = `<p><a href="#/payments">← ${t("receiptsPayments")}</a></p>
    <div class="head"><div><p class="sub">${t("dt_" + pm.kind)}</p><h1>${docRef(pm.kind, pm.number)} · ${num(pm.amount)}</h1></div>
      <div class="actions">${badge(pm.status)}${voidBadge(pm)}
        ${canRequestVoid ? `<button class="btn" type="button" id="voidBtn">${t("requestVoid")}</button>` : ""}
        ${canApproveVoid ? `<button class="btn primary" type="button" id="voidOk">${t("approveVoid")}</button>` : ""}
        ${pm.void_requested && can.edit ? `<button class="btn" type="button" id="voidNo">${t("withdrawVoid")}</button>` : ""}
        ${pm.status === "draft" && can.edit ? `<a class="btn" href="#/pay/${pm.id}/edit">${t("editDraft")}</a><button class="btn" type="button" id="delBtn">${t("deleteDraft")}</button>` : ""}
        ${canPost ? `<button class="btn primary" type="button" id="postBtn">${t("post")}</button>` : ""}
        <button class="btn" type="button" data-print aria-label="${esc(t("print"))}" title="${esc(t("print"))}">${icon("print")}</button></div></div>
    ${pm.status === "draft" && can.post && isPreparer ? `<p class="note" role="note">${t("sodNote")}</p>` : ""}
    ${pm.void_requested || pm.voided ? `<section class="panel" aria-labelledby="v-h"><h2 id="v-h">${t(pm.voided ? "voided" : "voidRequested")}</h2>
      <p>${tf("voidRequestLine", { user: esc(pm.void_requested_by), date: `<span class="num">${esc(pm.void_date)}</span>` })}</p>
      <p dir="auto">${esc(pm.void_reason)}</p>
      ${pm.void_requested && can.post && isVoidRequester ? `<p class="note" role="note">${t("voidSodNote")}</p>` : ""}
      ${pm.voided ? `<p class="note">${t("voidedNote")}</p>` : `<p class="help">${t("voidEffectHelp")}</p>`}</section>` : ""}
    <form class="form-grid" id="voidForm" hidden novalidate>
      <div class="field"><label for="vDate">${t("voidDate")}</label><input id="vDate" type="date" required min="${esc(pm.date)}" value="${esc(today() < pm.date ? pm.date : today())}"></div>
      <div class="field span2"><label for="vReason">${t("voidReason")}</label><input id="vReason" required minlength="5" maxlength="1000" dir="auto"></div>
      <div class="field end"><button class="btn primary" type="submit">${t("sendVoidRequest")}</button></div>
      <p class="help span2">${t("voidEffectHelp")}</p></form>
    <dl class="meta">${meta.map(([k, v]) => `<div class="meta-card"><dt>${t(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>
    <section class="panel table-panel"><table class="table"><caption><h2>${t("allocations")}</h2></caption>
      <thead><tr><th scope="col">${t("invoice")}</th><th scope="col">${t("date")}</th><th scope="col" class="amt">${t("total")}</th><th scope="col" class="amt">${t("allocated")}</th></tr></thead>
      <tbody>${pm.allocations.length ? pm.allocations.map((a) => `<tr><td><a href="#/inv/${a.invoice_id}">${docRef(a.doc_type, a.number)}</a></td><td>${iso(a.date)}</td>
        <td class="amt">${num(a.total)}</td><td class="amt">${num(a.amount)}</td></tr>`).join("") : `<tr><td colspan="4" class="empty">${t("noAllocations")}</td></tr>`}</tbody>
      <tfoot><tr class="sum"><th scope="row" colspan="3">${t("unallocated")}</th><td class="amt">${num(pm.unallocated)}</td></tr></tfoot></table></section>
    ${pm.unallocated > 0.005 && !pm.voided ? `<p class="note">${t("advanceNote")}</p>` : ""}
    ${pm.notes ? `<section class="panel"><h2>${t("notes")}</h2><p dir="auto">${esc(pm.notes)}</p></section>` : ""}
    ${histTable(hist)}`;
  bindPrint();
  const post = $("#postBtn");
  if (post) post.addEventListener("click", wrap(async () => { if (!confirm(t("postDocConfirm"))) return; await api("POST", `/api/payments/${pid}/post`); toast(t("docPosted")); route(); }));
  const del = $("#delBtn");
  if (del) del.addEventListener("click", wrap(async () => { if (!confirm(t("deleteConfirm"))) return; await api("DELETE", `/api/payments/${pid}`); toast(t("draftDeleted")); location.hash = "#/payments"; }));
  const vb = $("#voidBtn");
  if (vb) vb.addEventListener("click", () => { $("#voidForm").hidden = false; $("#vReason").focus(); });
  $("#voidForm").addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    await api("POST", `/api/payments/${pid}/void-request`, { date: $("#vDate").value, reason: $("#vReason").value }); toast(t("voidRequestSent")); route();
  }));
  const vo = $("#voidOk");
  if (vo) vo.addEventListener("click", wrap(async () => { if (!confirm(t("voidConfirm"))) return; await api("POST", `/api/payments/${pid}/void`); toast(t("voidDone")); route(); }));
  const vn = $("#voidNo");
  if (vn) vn.addEventListener("click", wrap(async () => { await api("DELETE", `/api/payments/${pid}/void-request`); toast(t("voidWithdrawn")); route(); }));
}

/* -------------------------------------------------------------------------------- customers / suppliers */
const partyFields = (p, dis) => `
  <div class="field span2"><label for="ptNameAr">${t("nameAr")}</label><input id="ptNameAr" required maxlength="200" dir="rtl" value="${esc(p ? p.name_ar : "")}" ${dis}></div>
  <div class="field span2"><label for="ptName">${t("nameEn")}</label><input id="ptName" required maxlength="200" dir="ltr" value="${esc(p ? p.name : "")}" ${dis}></div>
  <div class="field"><label for="ptVat">${t("vatNumber")}</label><input id="ptVat" inputmode="numeric" maxlength="15" dir="ltr" aria-describedby="ptVatH" value="${esc(p ? p.vat_number || "" : "")}" ${dis}><span class="help" id="ptVatH">${t("vatNumberHelp")}</span></div>
  <div class="field"><label for="ptCr">${t("crNumber")}</label><input id="ptCr" inputmode="numeric" maxlength="10" dir="ltr" value="${esc(p ? p.cr_number || "" : "")}" ${dis}></div>
  <div class="field"><label for="ptCity">${t("city")}</label><input id="ptCity" maxlength="100" dir="auto" value="${esc(p ? p.city || "" : "")}" ${dis}></div>
  <div class="field"><label for="ptPhone">${t("phone")}</label><input id="ptPhone" type="tel" maxlength="40" dir="ltr" value="${esc(p ? p.phone || "" : "")}" ${dis}></div>
  <div class="field span2"><label for="ptEmail">${t("email")}</label><input id="ptEmail" type="email" maxlength="200" dir="ltr" value="${esc(p ? p.email || "" : "")}" ${dis}></div>
  <div class="field span2"><label for="ptAddr">${t("address")}</label><input id="ptAddr" maxlength="300" dir="auto" value="${esc(p ? p.address || "" : "")}" ${dis}></div>`;
const partyBody = (active) => ({ name: $("#ptName").value, name_ar: $("#ptNameAr").value, vat_number: $("#ptVat").value || null, cr_number: $("#ptCr").value || null,
  city: $("#ptCity").value || null, phone: $("#ptPhone").value || null, email: $("#ptEmail").value || null, address: $("#ptAddr").value || null, active });

async function viewParties(main, kind) {
  const list = await api("GET", `/api/parties/${kind}`);
  const can = S.user.permissions.edit;
  main.innerHTML = `${head(t(kind + "s"), t(kind === "customer" ? "customersSub" : "suppliersSub"))}
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t(kind + "s")}</caption>
      <thead><tr><th scope="col">${t("name")}</th><th scope="col">${t("vatNumber")}</th><th scope="col">${t("city")}</th><th scope="col" class="amt">${t("balance")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${list.length ? list.map((p) => `<tr><td><a href="#/party/${p.id}" dir="auto">${esc(partyName(p))}</a></td><td>${p.vat_number ? iso(p.vat_number) : dash()}</td>
        <td dir="auto">${p.city ? esc(p.city) : dash()}</td><td class="amt">${num(p.balance)}</td><td>${p.active ? t("active") : `<span class="badge draft">${t("inactive")}</span>`}</td></tr>`).join("")
        : `<tr><td colspan="5" class="empty">${t(kind === "customer" ? "noCustomers" : "noSuppliers")}</td></tr>`}</tbody>
      ${list.length ? `<tfoot><tr><td colspan="3">${t("total")}</td><td class="amt">${num(list.reduce((s, p) => s + p.balance, 0))}</td><td></td></tr></tfoot>` : ""}</table></section>
    <p class="note">${t("balanceBasis")}</p>
    ${can ? `<section class="panel" aria-labelledby="pt-add"><h2 id="pt-add">${t(kind === "customer" ? "addCustomer" : "addSupplier")}</h2>
      <form id="ptForm" class="form-grid" novalidate>${partyFields(null, "")}<div class="field end"><button class="btn primary" type="submit">${t("add")}</button></div></form>
      <p class="err" id="ptErr" role="alert" hidden></p></section>` : ""}`;
  const f = $("#ptForm");
  if (f) f.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("POST", `/api/parties/${kind}`, partyBody(true)); toast(t("saved")); route(); }
    catch (ex) { const err = $("#ptErr"); err.textContent = ex.message; err.hidden = false; }
  });
}

async function viewParty(main, pid) {
  const r = range();
  // find the party in either list (the API is per kind)
  let kind = "customer", list = await api("GET", "/api/parties/customer"), p = list.find((x) => x.id === pid);
  if (!p) { kind = "supplier"; list = await api("GET", "/api/parties/supplier"); p = list.find((x) => x.id === pid); }
  if (!p) throw new Error(t("notFound"));
  const st = await api("GET", `/api/parties/${kind}/${pid}/statement?start=${r.start}&end=${r.end}`);
  const can = S.user.permissions.edit, dis = can ? "" : "disabled";
  const link = (x) => (x.kind === "invoice" ? `#/inv/${x.id}` : `#/pay/${x.id}`);
  main.innerHTML = `<p><a href="#/${kind}s">← ${t(kind + "s")}</a></p>
    ${head(`<span dir="auto">${esc(partyName(p))}</span>`, t(kind), can ? `<div class="actions">
      <a class="btn primary" href="#/inv/new?type=${kind === "customer" ? "sales" : "purchase"}">${icon("plus")}${t(kind === "customer" ? "newSalesInvoice" : "newPurchaseInvoice")}</a>
      <a class="btn" href="#/pay/new?kind=${kind === "customer" ? "receipt" : "payment"}&party=${pid}">${icon("plus")}${t(kind === "customer" ? "new_receipt" : "new_payment")}</a></div>` : "")}
    <section class="panel table-panel" aria-labelledby="pt-st"><h2 id="pt-st">${t("partyStatement")}</h2>${rangeForm(r)}${rangeErr}
      <table class="table"><caption class="sr-only">${t("partyStatement")}</caption>
      <thead><tr><th scope="col">${t("date")}</th><th scope="col">${t("document")}</th><th scope="col">${t("docType")}</th>
        <th scope="col" class="amt">${t("invoicesCol")}</th><th scope="col" class="amt">${t("settlementsCol")}</th><th scope="col" class="amt">${t("balance")}</th></tr></thead>
      <tbody><tr class="sum"><th scope="row" colspan="5">${t("openingBalance")}</th><td class="amt">${num(st.opening)}</td></tr>
        ${st.lines.map((x) => `<tr><td>${iso(x.date)}</td><td><a href="${link(x)}">${iso(x.ref)}</a></td><td>${t("dt_" + x.type)}</td>
          <td class="amt">${x.debit ? num(x.debit) : dash()}</td><td class="amt">${x.credit ? num(x.credit) : dash()}</td><td class="amt">${num(x.balance)}</td></tr>`).join("")}</tbody>
      <tfoot><tr class="grand"><th scope="row" colspan="5">${t("closingBalance")}</th><td class="amt">${num(st.closing)}</td></tr></tfoot></table>
      <p class="help">${t(kind === "customer" ? "custBalanceHelp" : "suppBalanceHelp")}</p></section>
    <section class="panel" aria-labelledby="pt-ed"><h2 id="pt-ed">${t("details")}</h2>
      <form id="ptForm" class="form-grid" novalidate>${partyFields(p, dis)}
        <div class="field"><label class="check"><input type="checkbox" id="ptActive" ${p.active ? "checked" : ""} ${dis}> ${t("active")}</label></div>
        ${can ? `<div class="field end"><button class="btn primary" type="submit">${t("save")}</button></div>` : ""}</form>
      <p class="err" id="ptErr" role="alert" hidden></p></section>`;
  bindRange(() => route());
  if (can) $("#ptForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("PUT", `/api/parties/${kind}/${pid}`, partyBody($("#ptActive").checked)); toast(t("saved")); route(); }
    catch (ex) { const err = $("#ptErr"); err.textContent = ex.message; err.hidden = false; }
  });
}

/* ------------------------------------------------------------------------------------------- aging */
const BUCKETS = ["current", "d1_30", "d31_60", "d61_90", "d90_plus"];
async function viewAging(main) {
  const q = query(), kind = q.get("kind") === "supplier" ? "supplier" : "customer";
  const asOf = q.get("as_of") || (today() < range().end ? today() : range().end);
  const a = await api("GET", `/api/reports/aging?kind=${kind}&as_of=${asOf}`);
  const cols = [...BUCKETS, "unallocated", "total"];
  main.innerHTML = `${head(t("agingReport"), t("agingSub"))}
    <div class="filters" role="group" aria-label="${esc(t("party"))}">${["customer", "supplier"].map((k) =>
      `<a class="chip" href="#/aging?kind=${k}&as_of=${asOf}" ${k === kind ? 'aria-current="true"' : ""}>${t(k + "s")}</a>`).join("")}</div>
    <form class="dates" id="agForm"><div class="field"><label for="agAsOf">${t("asOf")}</label><input id="agAsOf" type="date" required value="${esc(asOf)}"></div>
      <button class="btn" type="submit">${t("apply")}</button>
      <button class="btn" type="button" data-print aria-label="${esc(t("print"))}" title="${esc(t("print"))}">${icon("print")}</button></form>
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t("agingReport")}</caption>
      <thead><tr><th scope="col">${t(kind)}</th>${cols.map((c) => `<th scope="col" class="amt">${t("ag_" + c)}</th>`).join("")}</tr></thead>
      <tbody>${a.rows.length ? a.rows.map((r) => `<tr><td><a href="#/party/${r.party_id}" dir="auto">${esc(partyName(r))}</a></td>${cols.map((c) => `<td class="amt">${r[c] ? num(r[c]) : dash()}</td>`).join("")}</tr>`).join("")
        : `<tr><td colspan="${cols.length + 1}" class="empty">${t("noBalances")}</td></tr>`}</tbody>
      <tfoot><tr class="grand"><th scope="row">${t("total")}</th>${cols.map((c) => `<td class="amt">${num(a.totals[c])}</td>`).join("")}</tr></tfoot></table></section>
    <section class="panel" aria-labelledby="ag-rec"><h2 id="ag-rec">${t("reconciliation")}</h2>
      <dl class="meta"><div class="meta-card"><dt>${t("subledgerTotal")}</dt><dd>${num(a.totals.total)}</dd></div>
        <div class="meta-card"><dt>${t(kind === "customer" ? "controlReceivable" : "controlPayable")}</dt><dd>${num(a.control_balance)}</dd></div>
        <div class="meta-card"><dt>${t("difference")}</dt><dd>${a.reconciled ? `${num(0)} <span class="badge">${t("reconciled")}</span>` : `${num(a.difference)} <span class="badge danger">${t("notReconciled")}</span>`}</dd></div></dl>
      ${a.reconciled ? "" : `<p class="note" role="note">${t("reconDiffHelp")}</p>`}</section>
    <p class="note">${tf("agingBasis", { d: `<span class="num">${esc(a.as_of)}</span>` })}</p>`;
  bindPrint();
  $("#agForm").addEventListener("submit", (e) => { e.preventDefault(); location.hash = `#/aging?kind=${kind}&as_of=${$("#agAsOf").value}`; });
}
