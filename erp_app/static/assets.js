/* Masar ERP – fixed assets screens. Loaded after erp.js and trade.js and uses their helpers.
   Routes: #/assets[?as_of=…], #/asset/new, #/asset/{id}[/edit], #/depreciation[?run_date=…]
   The server computes every depreciation and disposal figure; the screens only show them. */
"use strict";

const assetName = (a) => (S.lang === "ar" ? a.name_ar || a.name : a.name || a.name_ar);
const acctOpts = (list, sel) => list.map((a) => `<option value="${esc(a.code)}" ${a.code === sel ? "selected" : ""}>${esc(a.code)} · ${esc(acctName(a))}</option>`).join("");
const assetBadge = (a) => (a.status === "disposed" ? `<span class="badge draft">${t("fa_disposed")}</span>`
  : a.disposal_pending ? `<span class="badge draft">${t("disposalRequested")}</span>` : `<span class="badge">${t("fa_active")}</span>`);
const blkLine = (b) => `<li>${tf("dblk_" + b.code, { n: b.count ?? "", d: `<span class="num">${esc(b.date || "")}</span>` })}</li>`;

async function routeAssets(section, p, main) {
  if (section === "assets") return viewAssets(main);
  if (section === "asset") {
    if (p[1] === "new") return viewAssetForm(main, null);
    if (p[2] === "edit") return viewAssetForm(main, +p[1]);
    return viewAsset(main, +p[1]);
  }
  if (section === "depreciation") return viewDepreciation(main);
  return false;
}

/* ------------------------------------------------------------------------------------------- register */
async function viewAssets(main) {
  const asOf = query().get("as_of") || today();
  const [list, reg] = await Promise.all([api("GET", "/api/assets"), api("GET", `/api/assets/register?as_of=${asOf}`)]);
  const rows = new Map(reg.assets.map((r) => [r.id, r]));
  main.innerHTML = `${head(t("fixedAssets"), t("assetsSub"),
      S.user.permissions.edit ? `<a class="btn primary" href="#/asset/new">${icon("plus")}${t("newAsset")}</a>` : "")}
    <form class="dates" id="asOfForm"><div class="field"><label for="faAsOf">${t("asOf")}</label><input id="faAsOf" type="date" required value="${esc(asOf)}"></div>
      <button class="btn" type="submit">${t("apply")}</button>
      <button class="btn" type="button" data-print aria-label="${esc(t("print"))}" title="${esc(t("print"))}">${icon("print")}</button></form>
    <section class="panel table-panel"><table class="table wide"><caption class="sr-only">${t("fixedAssets")}</caption>
      <thead><tr><th scope="col">${t("assetCode")}</th><th scope="col">${t("assetName")}</th><th scope="col">${t("inService")}</th><th scope="col">${t("lifeMonths")}</th>
        <th scope="col" class="amt">${t("cost")}</th><th scope="col" class="amt">${t("accumulatedDep")}</th><th scope="col" class="amt">${t("carryingAmount")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${list.length ? list.map((a) => {
        const r = rows.get(a.id);
        return `<tr><td><a href="#/asset/${a.id}" class="code">${esc(a.code)}</a></td><td dir="auto">${esc(assetName(a))}</td><td>${iso(a.in_service)}</td><td>${num(a.life_months, 0)}</td>
          <td class="amt">${r ? num(r.cost) : dash()}</td><td class="amt">${r ? num(r.booked) : dash()}</td><td class="amt">${r ? num(r.nbv) : dash()}</td><td>${assetBadge(a)}</td></tr>`;
      }).join("") : `<tr><td colspan="8" class="empty">${t("noAssets")}</td></tr>`}</tbody>
      ${list.length ? `<tfoot><tr class="grand"><th scope="row" colspan="4">${t("total")}</th><td class="amt">${num(reg.total_cost)}</td><td class="amt">${num(reg.total_booked)}</td><td class="amt">${num(reg.total_nbv)}</td><td></td></tr></tfoot>` : ""}</table></section>
    ${reg.reconciliation.length ? `<section class="panel table-panel"><table class="table"><caption><h2>${t("registerVsLedger")}</h2></caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col">${t("kind")}</th><th scope="col" class="amt">${t("perRegister")}</th><th scope="col" class="amt">${t("perLedger")}</th><th scope="col" class="amt">${t("difference")}</th></tr></thead>
      <tbody>${reg.reconciliation.map((r) => `<tr><td><span class="code">${iso(r.account_code)}</span> ${esc(acctName(r))}</td><td>${t("rk_" + r.kind)}</td>
        <td class="amt">${num(r.register)}</td><td class="amt">${num(r.ledger)}</td><td class="amt">${Math.abs(r.difference) < 0.005 ? num(0) : `<span class="badge danger">${num(r.difference)}</span>`}</td></tr>`).join("")}</tbody></table></section>
      <p class="note" role="note">${t(reg.reconciled ? "registerReconciled" : "registerDiffers")}</p>` : ""}
    <p class="help">${t("assetsHelp")}</p>`;
  $("#asOfForm").addEventListener("submit", (e) => { e.preventDefault(); history.replaceState(null, "", `#/assets?as_of=${$("#faAsOf").value}`); route(); });
  bindPrint();
}

/* ----------------------------------------------------------------------------------------------- form */
async function viewAssetForm(main, aid) {
  const a = aid ? await api("GET", `/api/assets/${aid}`) : null;
  if (a && !a.editable) { location.hash = `#/asset/${aid}`; return; }
  const accts = await loadAccounts(true);
  const assetAccts = accts.filter((x) => x.type === "asset" && !["cash", "receivable", "vat_input", "inventory"].includes(x.subtype));
  const expAccts = accts.filter((x) => x.type === "expense");
  if (!assetAccts.length || !expAccts.length) {
    main.innerHTML = `${head(t("newAsset"))}<section class="panel"><p class="empty">${t("noAssetAccounts")}</p><a class="btn" href="#/accounts">${t("accounts")}</a></section>`;
    return;
  }
  const v = a || { asset_account: "1510", accum_account: "1590", expense_account: "5410", residual: 0, opening_dep: 0 };
  const fld = (id, key, label, attrs, span = "") => `<div class="field ${span}"><label for="${id}">${t(label)}</label><input id="${id}" ${attrs} value="${esc(v[key] ?? "")}"></div>`;
  main.innerHTML = `<p><a href="${aid ? "#/asset/" + aid : "#/assets"}">← ${t("cancel")}</a></p>
    ${head(t(aid ? "editAsset" : "newAsset"), t("assetFormSub"))}
    <form id="aForm" class="panel" novalidate><div class="form-grid">
      ${fld("afCode", "code", "assetCode", 'required maxlength="40" dir="ltr"')}
      ${fld("afNameAr", "name_ar", "assetNameAr", 'required maxlength="200" dir="rtl"', "span2")}
      ${fld("afName", "name", "assetNameEn", 'required maxlength="200" dir="ltr"', "span2")}
      <div class="field span2"><label for="afAcc">${t("assetAccount")}</label><select id="afAcc">${acctOpts(assetAccts, v.asset_account)}</select></div>
      <div class="field span2"><label for="afAccum">${t("accumAccount")}</label><select id="afAccum">${acctOpts(assetAccts, v.accum_account)}</select></div>
      <div class="field span2"><label for="afExp">${t("depExpenseAccount")}</label><select id="afExp">${acctOpts(expAccts, v.expense_account)}</select></div>
      ${fld("afAcq", "acquired_on", "acquiredOn", 'type="date" required')}
      ${fld("afSvc", "in_service", "inService", 'type="date" required aria-describedby="afSvcH"')}
      ${fld("afCost", "cost", "costExVat", 'type="number" min="0.01" step="0.01" inputmode="decimal" required')}
      ${fld("afRes", "residual", "residualValue", 'type="number" min="0" step="0.01" inputmode="decimal"')}
      ${fld("afLife", "life_months", "lifeMonths", 'type="number" min="1" max="1200" step="1" inputmode="numeric" required')}
      ${fld("afOpen", "opening_dep", "openingDep", 'type="number" min="0" step="0.01" inputmode="decimal" aria-describedby="afOpenH"')}
      ${fld("afRef", "reference", "reference", 'maxlength="100" dir="auto"')}
      ${fld("afNotes", "notes", "notes", 'maxlength="1000" dir="auto"', "span2")}
    </div>
    <p class="help" id="afSvcH">${t("inServiceHelp")}</p><p class="help" id="afOpenH">${t("openingDepHelp")}</p>
    <p class="note" role="note">${t("assetNotPosted")}</p>
    <div class="actions"><button class="btn primary" type="submit">${t("save")}</button></div></form>`;
  $("#aForm").addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    const body = { code: $("#afCode").value, name: $("#afName").value, name_ar: $("#afNameAr").value, asset_account: $("#afAcc").value,
      accum_account: $("#afAccum").value, expense_account: $("#afExp").value, acquired_on: $("#afAcq").value, in_service: $("#afSvc").value,
      cost: +$("#afCost").value, residual: +$("#afRes").value || 0, life_months: +$("#afLife").value, opening_dep: +$("#afOpen").value || 0,
      reference: $("#afRef").value || null, notes: $("#afNotes").value || null };
    const r = await api(aid ? "PUT" : "POST", aid ? `/api/assets/${aid}` : "/api/assets", body);
    toast(t("saved")); location.hash = `#/asset/${r.id}`;
  }));
}

/* --------------------------------------------------------------------------------------------- detail */
async function viewAsset(main, aid) {
  const [a, accts] = await Promise.all([api("GET", `/api/assets/${aid}`), loadAccounts(true)]);
  const can = S.user.permissions, mine = a.disposal_pending && a.disposal_requested_by === S.user.username;
  const meta = [["assetAccount", iso(a.asset_account)], ["accumAccount", iso(a.accum_account)], ["depExpenseAccount", iso(a.expense_account)],
    ["acquiredOn", iso(a.acquired_on)], ["inService", iso(a.in_service)], ["lifeEnd", iso(a.life_end)], ["lifeMonths", num(a.life_months, 0)],
    ["cost", num(a.cost)], ["residualValue", num(a.residual)], ["openingDep", num(a.opening_dep)], ["accumulatedDep", num(a.booked)],
    ["carryingAmount", num(a.nbv)], ["reference", a.reference ? esc(a.reference) : dash()], ["createdBy", esc(a.created_by)]];
  const opt = (pred, sel) => acctOpts(accts.filter(pred), sel);
  const disposed = a.status === "disposed";
  main.innerHTML = `<p><a href="#/assets">← ${t("fixedAssets")}</a></p>
    <div class="head"><div><p class="sub">${esc(a.code)}</p><h1 dir="auto">${esc(assetName(a))}</h1></div>
      <div class="actions">${assetBadge(a)}
        ${a.editable && can.edit ? `<a class="btn" href="#/asset/${a.id}/edit">${t("edit")}</a><button class="btn" type="button" id="aDel">${t("delete")}</button>` : ""}</div></div>
    ${a.notes ? `<p dir="auto">${esc(a.notes)}</p>` : ""}
    <section class="panel"><dl class="meta">${meta.map(([k, v]) => `<div class="meta-card"><dt>${t(k)}</dt><dd>${v}</dd></div>`).join("")}</dl></section>
    ${disposed ? `<section class="panel" aria-labelledby="ad-h"><h2 id="ad-h">${t("disposal")}</h2><dl class="meta">
        <div><dt>${t("disposalDate")}</dt><dd>${iso(a.disposal_date)}</dd></div><div><dt>${t("proceedsExVat")}</dt><dd>${num(a.disposal_proceeds)}</dd></div>
        <div><dt>${t("vat")}</dt><dd>${num(a.disposal_vat)}</dd></div><div><dt>${t(a.disposal_gain < 0 ? "lossOnDisposal" : "gainOnDisposal")}</dt><dd>${num(Math.abs(a.disposal_gain))}</dd></div>
        <div><dt>${t("reason")}</dt><dd dir="auto">${esc(a.disposal_reason)}</dd></div>
        <div><dt>${t("approvedBy")}</dt><dd>${esc(a.disposed_by)}</dd></div>
        <div><dt>${t("journalEntry")}</dt><dd><a href="#/journals/${a.disposal_journal_id}">${num(a.disposal_journal_number, 0)}</a></dd></div></dl></section>` : ""}
    ${a.disposal_pending ? `<section class="panel" aria-labelledby="ap-h"><h2 id="ap-h">${t("disposalRequested")}</h2>
        <p>${tf("disposalPendingLine", { user: esc(a.disposal_requested_by), d: `<span class="num">${esc(a.disposal_date)}</span>`, a: fmt(a.disposal_proceeds) })}</p>
        <p dir="auto">${esc(a.disposal_reason)}</p><div id="apPrev"></div>
        ${mine && can.post ? `<p class="note" role="note">${t("disposalSodNote")}</p>` : ""}
        <div class="actions">${can.post && !mine ? `<button class="btn primary" type="button" id="apOk">${t("approveDisposal")}</button>` : ""}
          ${can.edit ? `<button class="btn" type="button" id="apNo">${t("withdrawDisposal")}</button>` : ""}</div></section>` : ""}
    ${!disposed && !a.disposal_pending && can.edit ? `<section class="panel" aria-labelledby="dq-h"><h2 id="dq-h">${t("disposeAsset")}</h2>
      <form id="dForm" class="form-grid" novalidate>
        <div class="field"><label for="dfDate">${t("disposalDate")}</label><input id="dfDate" type="date" required value="${esc(today())}"></div>
        <div class="field"><label for="dfAmt">${t("proceedsExVat")}</label><input id="dfAmt" type="number" min="0" step="0.01" inputmode="decimal" value="0"></div>
        <div class="field"><label for="dfVat">${t("vatCategory")}</label><select id="dfVat">${["S", "Z", "E"].map((c) => `<option value="${c}">${t("vat_" + c)}</option>`).join("")}</select></div>
        <div class="field span2"><label for="dfAcc">${t("proceedsAccount")}</label><select id="dfAcc">${opt((x) => x.type === "asset" && ["cash", "receivable"].includes(x.subtype))}</select></div>
        <div class="field span2"><label for="dfGain">${t("gainAccount")}</label><select id="dfGain">${opt((x) => x.type === "revenue", "4310")}</select></div>
        <div class="field span2"><label for="dfLoss">${t("lossAccount")}</label><select id="dfLoss">${opt((x) => x.type === "expense", "5710")}</select></div>
        <div class="field span2"><label for="dfWhy">${t("reason")}</label><input id="dfWhy" required maxlength="500" dir="auto"></div>
        <div class="field end"><button class="btn" type="button" id="dfPrev">${t("previewEntry")}</button></div></form>
      <div id="dfOut" aria-live="polite"></div>
      <p class="help">${t("disposalHelp")}</p>
      <div class="actions"><button class="btn primary" type="button" id="dfReq">${t("requestDisposal")}</button></div></section>` : ""}
    <section class="panel table-panel"><table class="table"><caption><h2>${t("depreciationBooked")}</h2></caption>
      <thead><tr><th scope="col">${t("runDate")}</th><th scope="col" class="amt">${t("amount")}</th><th scope="col">${t("journalEntry")}</th></tr></thead>
      <tbody>${a.opening_dep ? `<tr><td>${t("openingDep")}</td><td class="amt">${num(a.opening_dep)}</td><td>${dash()}</td></tr>` : ""}
        ${a.depreciation.map((d) => `<tr><td>${iso(d.run_date)}</td><td class="amt">${num(d.amount)}</td><td><a href="#/journals/${d.journal_id}">${num(d.journal_number, 0)}</a></td></tr>`).join("")}
        ${disposed && a.disposal_catchup ? `<tr><td>${t("catchupOnDisposal")} · ${iso(a.disposal_date)}</td><td class="amt">${num(a.disposal_catchup)}</td><td><a href="#/journals/${a.disposal_journal_id}">${num(a.disposal_journal_number, 0)}</a></td></tr>` : ""}
        ${!a.opening_dep && !a.depreciation.length && !(disposed && a.disposal_catchup) ? `<tr><td colspan="3" class="empty">${t("noDepreciationYet")}</td></tr>` : ""}</tbody></table></section>
    ${histTable(a.history)}`;
  const body = () => ({ disposal_date: $("#dfDate").value, disposal_proceeds: +$("#dfAmt").value || 0, disposal_vat_category: $("#dfVat").value,
    disposal_account: $("#dfAcc").value || null, gain_account: $("#dfGain").value, loss_account: $("#dfLoss").value, disposal_reason: $("#dfWhy").value || "-" });
  const showPreview = (p, el) => {
    el.innerHTML = `<table class="table"><caption>${t("disposalEntryPreview")}</caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col" class="amt">${t("debit")}</th><th scope="col" class="amt">${t("credit")}</th></tr></thead>
      <tbody>${p.lines.map((l) => `<tr><td><span class="code">${iso(l.account_code)}</span> ${esc(acctName(l))}</td><td class="amt">${l.debit ? num(l.debit) : dash()}</td><td class="amt">${l.credit ? num(l.credit) : dash()}</td></tr>`).join("")}</tbody></table>
      <p class="note">${tf("disposalFigures", { c: fmt(p.catchup), acc: fmt(p.accumulated), nbv: fmt(p.nbv), g: fmt(Math.abs(p.gain)), gl: t(p.gain < 0 ? "lossOnDisposal" : "gainOnDisposal") })}</p>`;
  };
  const del = $("#aDel");
  if (del) del.addEventListener("click", wrap(async () => {
    if (!confirm(t("deleteAssetConfirm"))) return;
    await api("DELETE", `/api/assets/${a.id}`); toast(t("deleted")); location.hash = "#/assets";
  }));
  const pv = $("#dfPrev");
  if (pv) pv.addEventListener("click", wrap(async () => showPreview(await api("POST", `/api/assets/${a.id}/disposal/preview`, body()), $("#dfOut"))));
  const rq = $("#dfReq");
  if (rq) rq.addEventListener("click", wrap(async () => {
    if (!$("#dfWhy").value.trim()) { $("#dfWhy").setAttribute("aria-invalid", "true"); $("#dfWhy").focus(); throw new Error(t("reasonRequired")); }
    await api("POST", `/api/assets/${a.id}/disposal`, body()); toast(t("disposalRequestedMsg")); route();
  }));
  if (a.disposal_pending) {
    try {
      showPreview(await api("POST", `/api/assets/${a.id}/disposal/preview`, { disposal_date: a.disposal_date, disposal_proceeds: a.disposal_proceeds,
        disposal_vat_category: a.disposal_vat_category, disposal_account: a.disposal_account, gain_account: a.gain_account, loss_account: a.loss_account,
        disposal_reason: a.disposal_reason }), $("#apPrev"));
    } catch (e) { $("#apPrev").innerHTML = `<p class="err" role="alert">${esc(e.message)}</p>`; }
  }
  const ok = $("#apOk");
  if (ok) ok.addEventListener("click", wrap(async () => {
    if (!confirm(t("disposalConfirm"))) return;
    await api("POST", `/api/assets/${a.id}/disposal/approve`); toast(t("assetDisposed")); route();
  }));
  const no = $("#apNo");
  if (no) no.addEventListener("click", wrap(async () => { await api("DELETE", `/api/assets/${a.id}/disposal`); toast(t("disposalWithdrawn")); route(); }));
}

/* -------------------------------------------------------------------------------------- depreciation */
async function viewDepreciation(main) {
  const rd = query().get("run_date") || today();
  const [pv, list] = await Promise.all([api("GET", `/api/depreciation?run_date=${rd}`), api("GET", "/api/depreciation/runs")]);
  const can = S.user.permissions, pending = pv.pending, mine = pending && pending.requested_by === S.user.username;
  const canRequest = can.edit && !pending && !pv.blockers.length && pv.total > 0;
  main.innerHTML = `${head(t("depreciationRuns"), t("depreciationSub"))}
    ${pv.last_run ? `<p class="note">${tf("lastRunLine", { d: `<span class="num">${esc(pv.last_run)}</span>` })}</p>` : ""}
    ${pending ? `<section class="panel" aria-labelledby="dr-p"><h2 id="dr-p">${t("runPending")}</h2>
        <p>${tf("runPendingLine", { user: esc(pending.requested_by), d: `<span class="num">${esc(pending.run_date)}</span>` })}</p>
        ${mine && can.post ? `<p class="note" role="note">${t("runSodNote")}</p>` : ""}
        <div class="actions">${can.post && !mine ? `<button class="btn primary" type="button" id="drOk">${t("approveRun")}</button>` : ""}
          ${can.edit ? `<button class="btn" type="button" id="drNo">${t("withdrawRun")}</button>` : ""}</div></section>` : ""}
    <section class="panel" aria-labelledby="dr-d"><h2 id="dr-d">${t("depreciateTo")}</h2>
      <form id="drForm" class="dates"><div class="field"><label for="drDate">${t("runDate")}</label><input id="drDate" type="date" required value="${esc(pv.run_date)}"></div>
        <button class="btn" type="submit">${t("apply")}</button></form>
      ${pv.blockers.length ? `<h3>${t("closingChecks")}</h3><ul class="checks">${pv.blockers.map(blkLine).join("")}</ul>` : ""}</section>
    <section class="panel table-panel"><table class="table"><caption><h2>${t("runPreview")}</h2></caption>
      <thead><tr><th scope="col">${t("assetCode")}</th><th scope="col">${t("assetName")}</th><th scope="col" class="amt">${t("amount")}</th></tr></thead>
      <tbody>${pv.assets.length ? pv.assets.map((x) => `<tr><td><a class="code" href="#/asset/${x.asset_id}">${esc(x.code)}</a></td><td dir="auto">${esc(assetName(x))}</td><td class="amt">${num(x.amount)}</td></tr>`).join("")
        : `<tr><td colspan="3" class="empty">${t("nothingToDepreciate")}</td></tr>`}</tbody>
      <tfoot><tr class="grand"><th scope="row" colspan="2">${t("total")}</th><td class="amt">${num(pv.total)}</td></tr></tfoot></table></section>
    ${pv.lines.length ? `<section class="panel table-panel"><table class="table"><caption><h2>${t("runEntryPreview")}</h2></caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col" class="amt">${t("debit")}</th><th scope="col" class="amt">${t("credit")}</th></tr></thead>
      <tbody>${pv.lines.map((l) => `<tr><td><span class="code">${iso(l.account_code)}</span> ${esc(acctName(l))}</td><td class="amt">${l.debit ? num(l.debit) : dash()}</td><td class="amt">${l.credit ? num(l.credit) : dash()}</td></tr>`).join("")}</tbody></table></section>` : ""}
    <p class="help">${t("depreciationHelp")}</p>
    ${can.edit ? `<div class="actions"><button class="btn primary" type="button" id="drReq" ${canRequest ? "" : "disabled"}>${t("requestRun")}</button></div>` : ""}
    <section class="panel table-panel"><table class="table"><caption><h2>${t("runHistory")}</h2></caption>
      <thead><tr><th scope="col">${t("runDate")}</th><th scope="col">${t("status")}</th><th scope="col" class="amt">${t("total")}</th><th scope="col">${t("requestedBy")}</th><th scope="col">${t("approvedBy")}</th><th scope="col">${t("journalEntry")}</th></tr></thead>
      <tbody>${list.length ? list.map((r) => `<tr><td>${iso(r.run_date)}</td><td>${t("dr_" + r.status)}</td><td class="amt">${r.total === null ? dash() : num(r.total)}</td>
        <td>${esc(r.requested_by)}</td><td>${r.posted_by ? esc(r.posted_by) : dash()}</td><td>${r.journal_id ? `<a href="#/journals/${r.journal_id}">${num(r.journal_number, 0)}</a>` : dash()}</td></tr>`).join("")
        : `<tr><td colspan="6" class="empty">${t("noRuns")}</td></tr>`}</tbody></table></section>`;
  $("#drForm").addEventListener("submit", (e) => { e.preventDefault(); history.replaceState(null, "", `#/depreciation?run_date=${$("#drDate").value}`); route(); });
  const req = $("#drReq");
  if (req) req.addEventListener("click", wrap(async () => { await api("POST", "/api/depreciation", { run_date: pv.run_date }); toast(t("runRequested")); route(); }));
  const ok = $("#drOk");
  if (ok) ok.addEventListener("click", wrap(async () => {
    if (!confirm(t("runConfirm"))) return;
    await api("POST", `/api/depreciation/${pending.id}/approve`); toast(t("runPosted")); route();
  }));
  const no = $("#drNo");
  if (no) no.addEventListener("click", wrap(async () => { await api("DELETE", `/api/depreciation/${pending.id}`); toast(t("runWithdrawn")); route(); }));
}
