/* Masar ERP – programme setup: the checklist (#/setup) and the opening balances (#/setup/opening).
   Loaded after erp.js and trade.js and uses their helpers. The server decides when each step is done. */
"use strict";

async function routeSetup(section, p, main) {
  if (section !== "setup") return false;
  return p[1] === "opening" ? viewOpening(main) : viewSetup(main);
}

const stepDetail = (s) => {
  if (s.code === "chart" && !s.done && s.missing.length) return tf("setupChartMissing", { list: s.missing.map((m) => t("sub_" + m)).join("، ") });
  if (s.code === "users" && !s.done) return tf("setupUsersCount", { e: s.editors, p: s.posters });
  if (s.code === "opening") {
    if (s.none) return t("setupNoOpeningMarked");
    const parts = [];
    if (s.journal) parts.push(tf("setupOpeningEntry", { n: s.journal.number, st: t("st_" + s.journal.status) }));
    if (s.opening_invoices_posted || s.opening_invoices_draft) parts.push(tf("setupOpeningInvoices", { p: s.opening_invoices_posted, d: s.opening_invoices_draft }));
    if (s.clearing_account && (s.journal || s.opening_invoices_posted)) parts.push(tf("setupClearing", { a: s.clearing_account, b: fmt(s.clearing_balance) }));
    return parts.join(" · ");
  }
  if (s.code === "assets") return s.registered ? t(s.done ? "registerReconciled" : "registerDiffers") : t("setupAssetsNone");
  return "";
};

async function viewSetup(main) {
  const s = await api("GET", "/api/setup");
  const can = S.user.permissions;
  main.innerHTML = `${head(t("programSetup"), t("setupSub"))}
    <p class="note" role="status">${t(s.complete ? "setupComplete" : "setupIncomplete")}</p>
    <ol class="steps">${s.steps.map((x, i) => `<li class="step ${x.done ? "done" : ""}">
        <span class="step-no" aria-hidden="true">${x.done ? icon("check") : i + 1}</span>
        <div><h2>${t("step_" + x.code)} ${x.required ? "" : `<span class="badge draft">${t("optional")}</span>`}
          <span class="sr-only">${t(x.done ? "stepDone" : "stepOpen")}</span></h2>
          <p class="help">${t("stepHelp_" + x.code)}</p>${stepDetail(x) ? `<p>${stepDetail(x)}</p>` : ""}
          <a class="btn" href="${x.link}">${t(x.done ? "review" : "open")}</a></div></li>`).join("")}</ol>
    ${can.settings ? `<section class="panel" aria-labelledby="no-op"><h2 id="no-op">${t("noOpeningTitle")}</h2><p class="help">${t("noOpeningHelp")}</p>
      <label class="check"><input type="checkbox" id="noOpen" ${s.steps.find((x) => x.code === "opening").none ? "checked" : ""}> ${t("noOpeningLabel")}</label></section>` : ""}`;
  const cb = $("#noOpen");
  if (cb) cb.addEventListener("change", wrap(async () => {
    try { await api("POST", "/api/setup/no-opening", { none: cb.checked }); toast(t("saved")); } finally { route(); }
  }));
}

/* ------------------------------------------------------------------------------------- opening balances */
async function viewOpening(main) {
  const o = await api("GET", "/api/setup/opening");
  const can = S.user.permissions, j = o.journal;
  const editable = can.edit && (!j || j.status === "draft");
  const cur = {};
  if (j) j.lines.filter((l) => l.account_code !== o.clearing_account).forEach((l) => { cur[l.account_code] = l; });
  const typeOf = (a) => t("type_" + a.type);
  main.innerHTML = `<p><a href="#/setup">← ${t("programSetup")}</a></p>
    ${head(t("openingBalances"), t("openingSub"))}
    ${!o.clearing_account ? `<p class="err" role="alert">${t("noClearingAccount")} <a href="#/accounts">${t("accounts")}</a></p>` : ""}
    ${j ? `<p class="note">${tf("openingEntryLine", { n: `<a href="#/journals/${j.id}">${num(j.number, 0)}</a>`, st: t("st_" + j.status) })}
      ${j.status === "draft" ? t("openingPostHint") : t("openingPostedHint")}</p>` : ""}
    <section class="panel" aria-labelledby="op-p"><h2 id="op-p">${t("openingPartiesTitle")}</h2><p class="help">${t("openingPartiesHelp")}</p>
      ${can.edit ? `<div class="actions"><a class="btn" href="#/inv/new?type=sales&opening=1">${t("newOpeningCustomer")}</a>
        <a class="btn" href="#/inv/new?type=purchase&opening=1">${t("newOpeningSupplier")}</a></div>` : ""}</section>
    <form id="opForm" novalidate>
      <div class="dates"><div class="field"><label for="opDate">${t("openingDate")}</label><input id="opDate" type="date" required value="${esc(j ? j.date : o.default_date || "")}" ${editable ? "" : "disabled"}></div></div>
      <section class="panel table-panel"><table class="table edit"><caption><h2>${t("openingEntryTitle")}</h2></caption>
        <thead><tr><th scope="col">${t("account")}</th><th scope="col">${t("type")}</th><th scope="col" class="amt">${t("debit")}</th><th scope="col" class="amt">${t("credit")}</th></tr></thead>
        <tbody>${o.accounts.map((a) => `<tr><td><span class="code">${iso(a.code)}</span> ${esc(acctName(a))}</td><td>${typeOf(a)}</td>
          <td class="amt"><input data-code="${esc(a.code)}" data-side="debit" type="number" min="0" step="0.01" inputmode="decimal" aria-label="${esc(t("debit"))} ${esc(a.code)}" value="${cur[a.code] && cur[a.code].debit ? cur[a.code].debit : ""}" ${editable ? "" : "disabled"}></td>
          <td class="amt"><input data-code="${esc(a.code)}" data-side="credit" type="number" min="0" step="0.01" inputmode="decimal" aria-label="${esc(t("credit"))} ${esc(a.code)}" value="${cur[a.code] && cur[a.code].credit ? cur[a.code].credit : ""}" ${editable ? "" : "disabled"}></td></tr>`).join("")}</tbody>
        <tfoot><tr class="sum"><th scope="row" colspan="2">${t("total")}</th><td class="amt" id="opDr"></td><td class="amt" id="opCr"></td></tr>
          <tr class="grand"><th scope="row" colspan="2">${tf("toClearing", { a: esc(o.clearing_account || "—") })}</th><td class="amt" id="opClr" colspan="2" aria-live="polite"></td></tr></tfoot></table></section>
      <p class="help">${t("openingHelp")}</p>
      ${editable ? `<div class="actions"><button class="btn primary" type="submit">${t(j ? "saveDraft" : "createOpening")}</button></div>` : ""}</form>`;
  const totals = () => {
    let dr = 0, cr = 0;
    $$("#opForm input[data-side]").forEach((i) => { const v = +i.value || 0; if (i.dataset.side === "debit") dr += v; else cr += v; });
    $("#opDr").innerHTML = num(dr); $("#opCr").innerHTML = num(cr);
    const d = round2(dr - cr);
    $("#opClr").innerHTML = d === 0 ? num(0) : `${num(Math.abs(d))} ${t(d > 0 ? "credit" : "debit")}`;
  };
  $("#opForm").addEventListener("input", totals); totals();
  $("#opForm").addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    const by = {};
    $$("#opForm input[data-side]").forEach((i) => { if (+i.value) (by[i.dataset.code] ||= { account_code: i.dataset.code })[i.dataset.side] = +i.value; });
    const body = { date: $("#opDate").value, lines: Object.values(by) };
    const r = await api(j ? "PUT" : "POST", j ? `/api/setup/opening/${j.id}` : "/api/setup/opening", body);
    toast(t("openingSaved")); location.hash = `#/journals/${r.id}`;
  }));
}
