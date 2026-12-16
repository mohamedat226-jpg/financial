/* General ledger screens (engagement tab "gl"): financial dashboard, journal entries, chart of accounts.
   Loaded after app.js and uses its helpers (S, $, $$, api, t, msg, fmsg, esc, fmt, wrap, toast, css, destroyCharts).
   Every figure shown comes from the server, which computes it from posted entries only. */
"use strict";

const GL = { accounts: null, dash: null, range: null };
const glAcctName = (a) => (a ? (S.lang === "ar" ? a.name_ar || a.account_name_ar : a.name || a.account_name) : "");
const glNum = (v, d = 2) => `<span class="num-iso">${esc(fmt(v, d))}</span>`;
const glBadge = (status) => `<span class="gl-badge ${status === "posted" ? "" : "draft"}">${esc(sl(status))}</span>`;
const glCss = (v) => getComputedStyle($(".gl") || document.documentElement).getPropertyValue(v).trim();   // scoped (dark theme maps tokens inside .gl)
const glIcon = (name) => `<svg class="gl-ico" width="20" height="20" aria-hidden="true"><use href="#gi-${name}"/></svg>`;

const GL_ICONS = `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
  <symbol id="gi-grid" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></symbol>
  <symbol id="gi-tree" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 5h4"/><path d="M11 5h10"/><path d="M7 12h4"/><path d="M15 12h6"/><path d="M7 19h4"/><path d="M15 19h6"/><path d="M5 5v14h2"/></symbol>
  <symbol id="gi-book" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6"/><path d="M9 12h6"/><path d="M9 16h4"/></symbol>
  <symbol id="gi-clip" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21 11-9 9a5 5 0 0 1-7-7l9-9a3.5 3.5 0 0 1 5 5l-9 9a2 2 0 0 1-3-3l8-8"/></symbol>
  <symbol id="gi-up" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 15V3"/><path d="m7 8 5-5 5 5"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/></symbol>
  <symbol id="gi-plus" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14"/><path d="M5 12h14"/></symbol>
  <symbol id="gi-x" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></symbol>
</defs></svg>`;

async function glAccounts(force) {
  if (!GL.accounts || force || GL.accounts.eid !== S.eid) GL.accounts = { eid: S.eid, list: await api("GET", `/api/engagements/${S.eid}/gl/accounts`) };
  return GL.accounts.list;
}

/* Entry point from renderEngagement: #e/{eid}/gl[/journals[/new|/{id}[/edit]]|/accounts] */
async function viewGl(v) {
  const p = S.glPath || [];
  const section = p[0] || "dashboard";
  const items = [["overview", [["dashboard", "glDashboard", "grid"]]],
    ["accounting", [["accounts", "glAccounts", "tree"], ["journals", "glJournals", "book"]]]];
  v.innerHTML = `${GL_ICONS}<div class="gl"><aside class="gl-side" aria-label="${esc(t("gl"))}"><nav>
    ${items.map(([g, list]) => `<p class="gl-group" id="glg-${g}">${t(g === "overview" ? "glNavOverview" : "glNavAccounting")}</p>
      <ul aria-labelledby="glg-${g}">${list.map(([k, label, ic]) => `<li><a href="#e/${S.eid}/gl/${k}" ${section === k ? 'aria-current="page"' : ""}>${glIcon(ic)}${t(label)}</a></li>`).join("")}</ul>`).join("")}
    </nav></aside><div class="gl-main" id="glMain"></div></div>`;
  const main = $("#glMain");
  if (section === "accounts") return glViewAccounts(main);
  if (section === "journals") {
    if (p[1] === "new") return glViewForm(main, null);
    if (p[1] && p[2] === "edit") return glViewForm(main, +p[1]);
    if (p[1]) return glViewJournal(main, +p[1]);
    return glViewJournals(main);
  }
  return glViewDashboard(main);
}

/* ------------------------------------------------------------------------------------ dashboard */
async function glViewDashboard(main) {
  const r = GL.range && GL.range.eid === S.eid ? GL.range : { eid: S.eid, start: S.eng.fy_start, end: S.eng.fy_end };
  GL.range = r;
  const d = await api("GET", `/api/engagements/${S.eid}/gl/dashboard?start=${encodeURIComponent(r.start)}&end=${encodeURIComponent(r.end)}`);
  const period = `${d.from.slice(8, 10)}/${d.from.slice(5, 7)} – ${d.to.slice(8, 10)}/${d.to.slice(5, 7)}`;
  const stat = (label, value) => `<div><dt>${t(label)}</dt><dd>${value}</dd></div>`;
  const kpi = (id, title, figure, stats) => `<section class="gl-kpi" aria-labelledby="${id}"><h2 id="${id}">${t(title)}</h2>
    <div class="gl-kpi-bot"><div class="gl-figure">${glNum(figure, 0)}</div><dl>${stats.join("")}</dl></div></section>`;
  const maxExp = Math.max(0, ...d.expenses_by_account.map((x) => x.amount));
  main.innerHTML = `<div class="gl-head"><div><h1>${t("glDashboard")}</h1><p class="gl-sub">${t("glDashSub")}</p></div>
    <form class="gl-dates" id="glRange"><div class="gl-field"><label for="glStart">${t("glFrom")}</label><input id="glStart" type="date" value="${esc(r.start)}" required></div>
    <div class="gl-field"><label for="glEnd">${t("glTo")}</label><input id="glEnd" type="date" value="${esc(r.end)}" required></div>
    <button class="gl-btn" type="submit">${t("glApply")}</button></form></div>
    <p class="gl-err" id="glRangeErr" role="alert" hidden></p>
    ${d.drafts ? `<p class="gl-note">${esc(fmsg("glDraftsExcluded", { n: d.drafts }))} · <a href="#e/${S.eid}/gl/journals">${t("glJournals")}</a></p>` : ""}
    <div class="gl-grid">
      ${kpi("k-rev", "glRevenue", d.revenue, [stat("glEntries", glNum(d.posted_entries, 0)), stat("glPeriod", `<span class="num-iso">${esc(period)}</span>`)])}
      ${kpi("k-net", "glNetProfit", d.net_profit, [stat("glExpenses", glNum(d.expenses, 0)), stat("glMargin", d.margin === null ? "—" : `<span class="num-iso">${esc((d.margin * 100).toFixed(1))}%</span>`)])}
      ${kpi("k-cash", "glCash", d.cash, [stat("glBalanceAt", `<span class="num-iso">${esc(d.to)}</span>`), stat("glCurrency", esc(d.currency))])}
      ${kpi("k-ar", "glReceivables", d.receivables, [stat("glPayables", glNum(d.payables, 0)), stat("glVatPayable", glNum(d.vat_payable, 0))])}
    </div>
    <div class="gl-grid gl-grid-charts">
      <section class="gl-panel" aria-labelledby="p-exp"><h2 id="p-exp">${t("glExpByAccount")}</h2>
        ${d.expenses_by_account.length ? d.expenses_by_account.map((x) => `<div class="gl-prow"><div class="gl-line"><span>${esc(glAcctName(x))}</span>${glNum(x.amount)}</div>
          <div class="gl-track" role="meter" aria-label="${esc(glAcctName(x))}" aria-valuemin="0" aria-valuemax="${esc(maxExp)}" aria-valuenow="${esc(x.amount)}"><div class="gl-fill" style="width:${maxExp > 0 ? Math.max(0, (100 * x.amount) / maxExp) : 0}%"></div></div></div>`).join("")
          : `<p class="gl-empty">${t("glNoPosted")}</p>`}</section>
      <section class="gl-panel" aria-labelledby="p-rve"><h2 id="p-rve">${t("glRevVsExp")}</h2>
        ${d.monthly.length ? `<div class="gl-chart"><canvas id="glChart" role="img" aria-label="${esc(t("glRevVsExp"))}"></canvas></div>
        <table class="sr-only"><caption>${t("glRevVsExp")}</caption><thead><tr><th scope="col">${t("glMonth")}</th><th scope="col">${t("glRevenue")}</th><th scope="col">${t("glExpenses")}</th></tr></thead>
        <tbody>${d.monthly.map((m) => `<tr><td>${esc(m.month)}</td><td>${esc(fmt(m.revenue))}</td><td>${esc(fmt(m.expenses))}</td></tr>`).join("")}</tbody></table>`
          : `<p class="gl-empty">${t("glNoPosted")}</p>`}</section>
    </div>`;
  $("#glRange").addEventListener("submit", (e) => {
    e.preventDefault();
    const s = $("#glStart").value, en = $("#glEnd").value, err = $("#glRangeErr");
    if (s > en) { err.textContent = msg("glRangeInvalid"); err.hidden = false; $("#glEnd").setAttribute("aria-invalid", "true"); return; }
    GL.range = { eid: S.eid, start: s, end: en }; glViewDashboard(main);
  });
  destroyCharts();
  if (window.Chart && d.monthly.length) {
    Chart.defaults.color = glCss("--color-text-muted"); Chart.defaults.font.family = glCss("--font");
    S.charts.push(new Chart($("#glChart"), { type: "bar",
      data: { labels: d.monthly.map((m) => m.month), datasets: [
        { label: t("glRevenue"), data: d.monthly.map((m) => m.revenue), backgroundColor: glCss("--color-accent"), borderRadius: 6, maxBarThickness: 22 },
        { label: t("glExpenses"), data: d.monthly.map((m) => m.expenses), backgroundColor: glCss("--color-text"), borderRadius: 6, maxBarThickness: 22 }] },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
        plugins: { legend: { position: "bottom", rtl: S.lang === "ar" }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmt(c.raw)}` } } },
        scales: { x: { reverse: S.lang === "ar", grid: { display: false } }, y: { beginAtZero: true, position: S.lang === "ar" ? "right" : "left", grid: { color: glCss("--color-border") } } } } }));
  }
}

/* ------------------------------------------------------------------------------- journal list */
async function glViewJournals(main) {
  const list = await api("GET", `/api/engagements/${S.eid}/gl/journals`);
  const can = S.user.permissions.edit && S.eng.status !== "finalized";
  main.innerHTML = `<div class="gl-head"><div><h1>${t("glJournals")}</h1><p class="gl-sub">${t("glJournalsSub")}</p></div>
    ${can ? `<a class="gl-btn primary" href="#e/${S.eid}/gl/journals/new">${glIcon("plus")}${t("glNewEntry")}</a>` : ""}</div>
    <section class="gl-panel gl-table-panel"><table class="gl-table"><caption class="sr-only">${t("glJournals")}</caption>
      <thead><tr><th scope="col">${t("glNumber")}</th><th scope="col">${t("glDate")}</th><th scope="col">${t("glDescription")}</th><th scope="col">${t("glReference")}</th>
      <th scope="col" class="amt">${t("glAmount")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${list.length ? list.map((j) => `<tr><td><a href="#e/${S.eid}/gl/journals/${j.id}">${glNum(j.number, 0)}</a></td><td><span class="num-iso">${esc(j.date)}</span></td>
        <td dir="auto">${esc(j.description)}</td><td dir="auto">${j.reference ? esc(j.reference) : `<span aria-label="${t("glNotSet")}">—</span>`}</td>
        <td class="amt">${glNum(j.total)}</td><td>${glBadge(j.status)}</td></tr>`).join("")
        : `<tr><td colspan="6" class="gl-empty">${t("glNoEntries")}</td></tr>`}</tbody></table></section>`;
}

/* ----------------------------------------------------------------------------- journal detail */
async function glViewJournal(main, jid) {
  const j = await api("GET", `/api/engagements/${S.eid}/gl/journals/${jid}`);
  const locked = S.eng.status === "finalized", can = S.user.permissions;
  const dash = `<span aria-label="${t("glNotSet")}">—</span>`;
  const meta = [["glDate", `<span class="num-iso">${esc(j.date)}</span>`], ["glReference", j.reference ? esc(j.reference) : dash],
    ["glCreatedBy", esc(j.created_by)], ["glSource", t("glSourceManual")]];
  if (j.status === "posted") meta.push(["glPostedBy", `${esc(j.posted_by)} · <span class="num-iso">${esc((j.posted_at || "").slice(0, 10))}</span>`]);
  const balanced = Math.abs(j.total_debit - j.total_credit) < 0.005;
  const isPreparer = (j.preparers || []).includes(S.user.username);   // maker-checker: the server refuses it too
  const canPost = j.status === "draft" && !locked && can.approve && !isPreparer;
  main.innerHTML = `<p><a href="#e/${S.eid}/gl/journals">← ${t("glBack")}</a></p>
    <div class="gl-head"><div><p class="gl-sub">${t("glEntry")} ${glNum(j.number, 0)}</p><h1 dir="auto">${esc(j.description)}</h1></div>
      <div class="gl-actions">${glBadge(j.status)}
      ${j.status === "draft" && !locked && can.edit ? `<a class="gl-btn" href="#e/${S.eid}/gl/journals/${j.id}/edit">${t("glEdit")}</a>` : ""}
      ${canPost ? `<button class="gl-btn primary" type="button" id="glPost">${t("glPost")}</button>` : ""}</div></div>
    ${j.status === "draft" && !locked && can.approve && isPreparer ? `<p class="gl-help" role="note">${t("glSodNote")}</p>` : ""}
    <dl class="gl-meta">${meta.map(([k, v]) => `<div class="gl-meta-card"><dt>${t(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>
    <section class="gl-panel gl-table-panel"><table class="gl-table"><caption><h2>${t("glLines")}</h2></caption>
      <thead><tr><th scope="col">${t("glAccount")}</th><th scope="col">${t("glDescription")}</th><th scope="col" class="amt">${t("glDebit")}</th><th scope="col" class="amt">${t("glCredit")}</th></tr></thead>
      <tbody>${j.lines.map((l) => `<tr><td><span class="gl-code num-iso">${esc(l.account_code)}</span> ${esc(glAcctName(l))}</td><td class="gl-desc" dir="auto">${esc(l.description || "")}</td>
        <td class="amt">${l.debit ? glNum(l.debit) : dash}</td><td class="amt">${l.credit ? glNum(l.credit) : dash}</td></tr>`).join("")}</tbody>
      <tfoot><tr><td colspan="2">${t("glTotal")} ${balanced ? "" : `<span class="gl-badge danger">${t("glNotBalanced")}</span>`}</td>
        <td class="amt">${glNum(j.total_debit)}</td><td class="amt">${glNum(j.total_credit)}</td></tr></tfoot></table></section>
    <div class="gl-grid">
      <section class="gl-panel" aria-labelledby="g-exp"><h2 id="g-exp">${t("glExplanation")}</h2>
        <p class="gl-help" id="g-exp-h">${t("glExplanationHelp")}</p>
        <textarea id="glExpl" aria-labelledby="g-exp" aria-describedby="g-exp-h" maxlength="4000" placeholder="${esc(t("glExplanationPh"))}" ${locked || !can.edit ? "disabled" : ""}>${esc(j.explanation || "")}</textarea>
        ${j.explanation_by ? `<p class="gl-help">${esc(j.explanation_by)} · <span class="num-iso">${esc(j.explanation_at.slice(0, 10))}</span></p>` : ""}
        ${locked || !can.edit ? "" : `<button class="gl-btn primary" type="button" id="glSaveExpl">${t("glSaveExplanation")}</button>`}</section>
      <section class="gl-panel" aria-labelledby="g-att"><h2 id="g-att">${t("glAttachments")}${glIcon("clip").replace('class="gl-ico"', 'class="gl-ico gl-title-ico"')}</h2>
        <p class="gl-help">${t("glAttachHelp")}</p>
        <ul class="gl-files">${j.attachments.length ? j.attachments.map((a) => `<li><a href="#" data-att="${a.id}" dir="auto">${esc(a.original_name)}</a>
          <span class="gl-help">${esc(a.uploaded_by)} · <span class="num-iso">${esc(a.uploaded_at.slice(0, 10))}</span></span></li>`).join("") : `<li class="gl-empty">${t("glNoAttachments")}</li>`}</ul>
        ${locked || !can.edit ? "" : `<label class="gl-btn gl-upload">${glIcon("up")}<span>${t("glUpload")}</span><input type="file" id="glFile" class="sr-only" accept="application/pdf,image/png,image/jpeg"></label>`}</section>
    </div>`;
  const post = $("#glPost");
  if (post) post.addEventListener("click", wrap(async () => {
    if (!confirm(msg("glPostConfirm"))) return;
    await api("POST", `/api/engagements/${S.eid}/gl/journals/${jid}/post`); toast(msg("glPosted")); glViewJournal(main, jid);
  }));
  const se = $("#glSaveExpl");
  if (se) se.addEventListener("click", wrap(async () => {
    await api("PUT", `/api/engagements/${S.eid}/gl/journals/${jid}/explanation`, { text: $("#glExpl").value }); toast(msg("saved")); glViewJournal(main, jid);
  }));
  const fi = $("#glFile");
  if (fi) fi.addEventListener("change", wrap(async () => {
    if (!fi.files.length) return;
    const fd = new FormData(); fd.append("file", fi.files[0]);
    await api("POST", `/api/engagements/${S.eid}/gl/journals/${jid}/attachments`, fd); toast(msg("glAttached")); glViewJournal(main, jid);
  }));
  $$("[data-att]", main).forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); download("GET", `/api/engagements/${S.eid}/gl/attachments/${a.dataset.att}`); }));
}

/* -------------------------------------------------------------------------- new / edit entry */
async function glViewForm(main, jid) {
  const accts = await glAccounts(true);
  const j = jid ? await api("GET", `/api/engagements/${S.eid}/gl/journals/${jid}`) : null;
  if (j && j.status !== "draft") { location.hash = `e/${S.eid}/gl/journals/${jid}`; return; }
  if (!accts.length) {
    main.innerHTML = `<div class="gl-head"><h1>${t("glNewEntry")}</h1></div><section class="gl-panel"><p class="gl-empty">${t("glNoAccounts")}</p>
      <a class="gl-btn" href="#e/${S.eid}/gl/accounts">${t("glAccounts")}</a></section>`;
    return;
  }
  const lines = j ? j.lines.map((l) => ({ ...l })) : [{}, {}];
  const opts = (sel) => `<option value="">${t("glChoose")}</option>` + accts.map((a) => `<option value="${esc(a.code)}" ${a.code === sel ? "selected" : ""}>${esc(a.code)} · ${esc(glAcctName(a))}</option>`).join("");
  const row = (l, i) => `<tr data-i="${i}">
    <td><select aria-label="${t("glAccount")} ${i + 1}" data-k="account_code" required>${opts(l.account_code)}</select></td>
    <td><input aria-label="${t("glDescription")} ${i + 1}" data-k="description" maxlength="300" value="${esc(l.description || "")}" dir="auto"></td>
    <td class="amt"><input aria-label="${t("glDebit")} ${i + 1}" data-k="debit" type="number" min="0" step="0.01" inputmode="decimal" value="${l.debit ? esc(l.debit) : ""}"></td>
    <td class="amt"><input aria-label="${t("glCredit")} ${i + 1}" data-k="credit" type="number" min="0" step="0.01" inputmode="decimal" value="${l.credit ? esc(l.credit) : ""}"></td>
    <td><button type="button" class="gl-icon-btn" data-rm="${i}" aria-label="${t("glRemoveLine")} ${i + 1}">${glIcon("x")}</button></td></tr>`;
  main.innerHTML = `<p><a href="#e/${S.eid}/gl/journals${jid ? "/" + jid : ""}">← ${t(jid ? "glCancel" : "glBack")}</a></p>
    <div class="gl-head"><h1>${t(jid ? "glEdit" : "glNewEntry")}</h1></div>
    <form id="glForm" novalidate>
      <div class="gl-meta gl-form-meta">
        <div class="gl-field"><label for="jfDate">${t("glDate")}</label><input id="jfDate" type="date" required value="${esc(j ? j.date : new Date().toISOString().slice(0, 10))}"></div>
        <div class="gl-field gl-span2"><label for="jfDesc">${t("glDescription")}</label><input id="jfDesc" required maxlength="300" dir="auto" value="${esc(j ? j.description : "")}"></div>
        <div class="gl-field"><label for="jfRef">${t("glReference")}</label><input id="jfRef" maxlength="100" dir="auto" value="${esc(j ? j.reference || "" : "")}"></div>
      </div>
      <section class="gl-panel gl-table-panel"><table class="gl-table gl-edit"><caption><h2>${t("glLines")}</h2></caption>
        <thead><tr><th scope="col">${t("glAccount")}</th><th scope="col">${t("glDescription")}</th><th scope="col" class="amt">${t("glDebit")}</th><th scope="col" class="amt">${t("glCredit")}</th><th><span class="sr-only">${t("glRemoveLine")}</span></th></tr></thead>
        <tbody id="jfLines"></tbody>
        <tfoot><tr><td><button type="button" class="gl-btn" id="jfAdd">${glIcon("plus")}${t("glAddLine")}</button></td><td id="jfBal" aria-live="polite"></td>
          <td class="amt" id="jfTd"></td><td class="amt" id="jfTc"></td><td></td></tr></tfoot></table></section>
      <p class="gl-err" id="jfErr" role="alert" hidden></p>
      <div class="gl-actions"><button class="gl-btn primary" type="submit">${t("glSaveDraft")}</button></div>
    </form>`;
  const read = () => $$("#jfLines tr").forEach((tr) => {
    const l = lines[+tr.dataset.i];
    $$("[data-k]", tr).forEach((el) => { l[el.dataset.k] = el.dataset.k === "debit" || el.dataset.k === "credit" ? (el.value === "" ? 0 : +el.value) : el.value; });
  });
  const totals = () => {
    read();
    const td = lines.reduce((s, l) => s + (+l.debit || 0), 0), tc = lines.reduce((s, l) => s + (+l.credit || 0), 0), diff = Math.round((td - tc) * 100) / 100;
    $("#jfTd").innerHTML = glNum(td); $("#jfTc").innerHTML = glNum(tc);
    $("#jfBal").innerHTML = Math.abs(diff) < 0.005 && td > 0 ? `<span class="gl-badge">${t("glBalanced")}</span>`
      : `<span class="gl-badge danger">${t("glNotBalanced")}</span> ${t("glDifference")} ${glNum(diff)}`;
    return { td, tc, diff };
  };
  const draw = () => {
    $("#jfLines").innerHTML = lines.map(row).join("");
    $$("#jfLines input, #jfLines select").forEach((el) => el.addEventListener("input", totals));
    $$("[data-rm]").forEach((b) => b.addEventListener("click", () => { read(); if (lines.length > 2) { lines.splice(+b.dataset.rm, 1); draw(); } }));
    totals();
  };
  draw();
  $("#jfAdd").addEventListener("click", () => { read(); lines.push({}); draw(); $(`#jfLines tr:last-child select`).focus(); });
  $("#glForm").addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    const { diff } = totals(), err = $("#jfErr");
    const problem = !$("#jfDate").value ? "glNeedDate" : !$("#jfDesc").value.trim() ? "glNeedDesc"
      : lines.length < 2 ? "glNeedTwoLines" : lines.some((l) => !l.account_code) ? "glNeedAccount"
      : lines.some((l) => (+l.debit > 0) === (+l.credit > 0) || +l.debit < 0 || +l.credit < 0) ? "glOneSide"
      : Math.abs(diff) >= 0.005 ? "glUnbalanced" : null;
    if (problem) { err.textContent = msg(problem); err.hidden = false; return; }
    err.hidden = true;
    const body = { date: $("#jfDate").value, description: $("#jfDesc").value, reference: $("#jfRef").value || null,
      lines: lines.map((l) => ({ account_code: l.account_code, description: l.description || null, debit: +l.debit || 0, credit: +l.credit || 0 })) };
    const r = jid ? await api("PUT", `/api/engagements/${S.eid}/gl/journals/${jid}`, body) : await api("POST", `/api/engagements/${S.eid}/gl/journals`, body);
    toast(msg("glDraftSaved")); location.hash = `e/${S.eid}/gl/journals/${r.id}`;
  }));
}

/* --------------------------------------------------------------------------- chart of accounts */
async function glViewAccounts(main) {
  const accts = await glAccounts(true);
  const can = S.user.permissions.edit && S.eng.status !== "finalized";
  const types = ["asset", "liability", "equity", "revenue", "expense"], subs = ["cash", "receivable", "payable", "inventory", "vat_input", "vat_output"];
  main.innerHTML = `<div class="gl-head"><div><h1>${t("glAccounts")}</h1><p class="gl-sub">${t("glAccountsSub")}</p></div>
    ${can ? `<button class="gl-btn" type="button" id="glStd">${t("glLoadStandard")}</button>` : ""}</div>
    <section class="gl-panel gl-table-panel"><table class="gl-table"><caption class="sr-only">${t("glAccounts")}</caption>
      <thead><tr><th scope="col">${t("glCode")}</th><th scope="col">${t("glName")}</th><th scope="col">${t("glType")}</th><th scope="col">${t("glSubtype")}</th></tr></thead>
      <tbody>${accts.length ? accts.map((a) => `<tr><td class="num-iso">${esc(a.code)}</td><td dir="auto">${esc(glAcctName(a))}</td><td>${t("glT_" + a.type)}</td>
        <td>${a.subtype ? t("glS_" + a.subtype) : `<span aria-label="${t("glNotSet")}">—</span>`}</td></tr>`).join("")
        : `<tr><td colspan="4" class="gl-empty">${t("glNoAccounts")}</td></tr>`}</tbody></table></section>
    ${can ? `<section class="gl-panel" aria-labelledby="g-add"><h2 id="g-add">${t("glAddAccount")}</h2>
      <form id="glAcc" class="gl-meta gl-form-meta">
        <div class="gl-field"><label for="acCode">${t("glCode")}</label><input id="acCode" name="code" required maxlength="20" inputmode="numeric"></div>
        <div class="gl-field"><label for="acName">${t("glNameEn")}</label><input id="acName" name="name" required maxlength="120" dir="ltr"></div>
        <div class="gl-field"><label for="acNameAr">${t("glNameAr")}</label><input id="acNameAr" name="name_ar" required maxlength="120" dir="rtl"></div>
        <div class="gl-field"><label for="acType">${t("glType")}</label><select id="acType" name="type">${types.map((x) => `<option value="${x}">${t("glT_" + x)}</option>`).join("")}</select></div>
        <div class="gl-field"><label for="acSub">${t("glSubtype")}</label><select id="acSub" name="subtype"><option value="">—</option>${subs.map((x) => `<option value="${x}">${t("glS_" + x)}</option>`).join("")}</select></div>
        <div class="gl-field gl-field-end"><button class="gl-btn primary" type="submit">${t("glAddAccount")}</button></div>
      </form></section>` : ""}`;
  const std = $("#glStd");
  if (std) std.addEventListener("click", wrap(async () => {
    const r = await api("POST", `/api/engagements/${S.eid}/gl/accounts/standard`); toast(fmsg("glChartLoaded", { n: r.added })); glViewAccounts(main);
  }));
  const f = $("#glAcc");
  if (f) f.addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    await api("POST", `/api/engagements/${S.eid}/gl/accounts`, { code: $("#acCode").value, name: $("#acName").value, name_ar: $("#acNameAr").value, type: $("#acType").value, subtype: $("#acSub").value || null });
    toast(msg("glAccountAdded")); glViewAccounts(main);
  }));
}
