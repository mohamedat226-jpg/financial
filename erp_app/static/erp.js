/* Masar ERP – single-page UI (vanilla JS, EN/AR with RTL). Every figure comes from the server, which computes it
   from posted entries only. Routes: #/dashboard, #/accounts, #/journals[/new|/{id}[/edit]], #/ledger, #/trial-balance,
   #/income, #/balance-sheet, #/vat, #/settings, #/users; sales and purchases routes are in trade.js, fixed assets in assets.js */
"use strict";

const S = { token: sessionStorage.getItem("erpTok"), user: null, company: null, accounts: null, range: null, charts: [],
  lang: localStorage.getItem("erpLang") || "ar", theme: localStorage.getItem("erpTheme") || "auto" };
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const t = (k) => (I18N[S.lang] && I18N[S.lang][k]) ?? I18N.en[k] ?? k;
const tf = (k, vars) => t(k).replace(/\{(\w+)\}/g, (_m, v) => vars[v]);
const fmt = (n, d = 2) => (n === null || n === undefined || Number.isNaN(+n) ? "" : (+n).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
const num = (n, d = 2) => `<span class="num">${esc(fmt(n, d))}</span>`;
const iso = (v) => `<span class="num">${esc(v)}</span>`;
const dash = () => `<span aria-label="${esc(t("notSet"))}">—</span>`;
const acctName = (a) => (a ? (S.lang === "ar" ? a.name_ar || a.account_name_ar : a.name || a.account_name) : "");
const cssv = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();
const today = () => new Date().toISOString().slice(0, 10);

const ICONS = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  tree: '<path d="M3 5h4"/><path d="M11 5h10"/><path d="M7 12h4"/><path d="M15 12h6"/><path d="M7 19h4"/><path d="M15 19h6"/><path d="M5 5v14h2"/>',
  book: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6"/><path d="M9 12h6"/><path d="M9 16h4"/>',
  ledger: '<path d="M4 4h16v16H4z"/><path d="M4 9h16"/><path d="M10 9v11"/>',
  scale: '<path d="M12 3v18"/><path d="M5 21h14"/><path d="m5 8 3 7H2z"/><path d="m19 8 3 7h-6z"/><path d="M5 8h14"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>',
  sheet: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 7h8"/><path d="M8 11h8"/><path d="M8 15h5"/>',
  percent: '<path d="M19 5 5 19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/>',
  building: '<rect x="4" y="3" width="16" height="18" rx="1"/><path d="M9 7h1"/><path d="M14 7h1"/><path d="M9 11h1"/><path d="M14 11h1"/><path d="M10 21v-4h4v4"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7"/><path d="M18 14a6 6 0 0 1 3.5 6"/>',
  out: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
  clip: '<path d="m21 11-9 9a5 5 0 0 1-7-7l9-9a3.5 3.5 0 0 1 5 5l-9 9a2 2 0 0 1-3-3l8-8"/>',
  up: '<path d="M12 15V3"/><path d="m7 8 5-5 5 5"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>',
  plus: '<path d="M12 5v14"/><path d="M5 12h14"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  print: '<path d="M6 9V3h12v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M6 14h12v7H6z"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  receipt: '<path d="M5 3h14v18l-3-2-2 2-2-2-2 2-2-2-3 2z"/><path d="M9 8h6"/><path d="M9 12h6"/>',
  cart: '<circle cx="9" cy="20" r="1.5"/><circle cx="18" cy="20" r="1.5"/><path d="M2 3h3l2.7 12.4a2 2 0 0 0 2 1.6h7.6a2 2 0 0 0 2-1.5L21 8H6"/>',
  cash: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 12h.01"/><path d="M18 12h.01"/>',
  person: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  truck: '<path d="M3 6h11v10H3z"/><path d="M14 10h4l3 3v3h-7z"/><circle cx="7" cy="18" r="2"/><circle cx="17" cy="18" r="2"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  box: '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
  down: '<path d="M3 7l6 6 4-4 8 8"/><path d="M21 11v6h-6"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/>',
};
const icon = (n, cls = "ico") => `<svg class="${cls}" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[n]}</svg>`;

/* ------------------------------------------------------------------------------------------ plumbing */
async function api(method, path, body) {
  const opt = { method, headers: {} };
  if (S.token) opt.headers.Authorization = "Bearer " + S.token;
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  if (r.status === 401 && path !== "/api/login") { signOut(true); throw new Error(t("sessionExpired")); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : r;
  if (!r.ok) {
    let d = data && data.detail !== undefined ? data.detail : r.statusText;
    if (Array.isArray(d)) d = d.map((x) => x.msg || JSON.stringify(x)).join("; ");
    throw new Error(typeof d === "string" ? d : JSON.stringify(d));
  }
  return data;
}
function toast(text, bad) {
  const el = $("#toast");
  el.textContent = text; el.className = "toast" + (bad ? " bad" : ""); el.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { el.hidden = true; }, 4000);
}
const wrap = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };
async function download(path) {
  const r = await fetch(path, { headers: { Authorization: "Bearer " + S.token } });
  if (!r.ok) return toast(t("downloadFailed"), true);
  const name = decodeURIComponent((r.headers.get("content-disposition") || "").match(/filename\*?=(?:UTF-8'')?"?([^";]+)/i)?.[1] || "file");
  const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function destroyCharts() { S.charts.forEach((c) => c.destroy()); S.charts = []; }
async function loadAccounts(force) { if (!S.accounts || force) S.accounts = await api("GET", "/api/accounts"); return S.accounts; }
function defaultRange() {
  const y = new Date().getFullYear();
  return { start: S.company.fy_start || `${y}-01-01`, end: S.company.fy_end || `${y}-12-31` };
}
const range = () => (S.range ||= defaultRange());

function applyPrefs() {
  document.documentElement.lang = S.lang;
  document.documentElement.dir = S.lang === "ar" ? "rtl" : "ltr";
  if (S.theme === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.dataset.theme = S.theme;
  document.title = t("appName");
}
function signOut(expired) {
  if (!expired && S.token) fetch("/api/logout", { method: "POST", headers: { Authorization: "Bearer " + S.token } });
  sessionStorage.removeItem("erpTok"); S.token = null; S.user = null; S.company = null; S.accounts = null; S.range = null;
  render();
}

/* --------------------------------------------------------------------------------------------- login */
function viewLogin() {
  $("#app").innerHTML = `<main class="login"><form class="card login-card" id="loginForm">
      <div class="brand-row"><span class="brand-tile" aria-hidden="true">م</span><div><p class="brand-name">${t("appName")}</p><p class="brand-sub">MASAR ERP</p></div></div>
      <h1>${t("signIn")}</h1>
      <div class="field"><label for="lu">${t("username")}</label><input id="lu" autocomplete="username" required dir="ltr"></div>
      <div class="field"><label for="lp">${t("password")}</label><input id="lp" type="password" autocomplete="current-password" required dir="ltr"></div>
      <p class="err" id="lerr" role="alert" hidden></p>
      <button class="btn primary block" type="submit">${t("signIn")}</button>
      <button class="btn ghost block" type="button" id="lLang">${icon("globe")}${t("otherLang")}</button>
    </form></main>`;
  $("#lLang").addEventListener("click", () => { S.lang = S.lang === "ar" ? "en" : "ar"; localStorage.setItem("erpLang", S.lang); applyPrefs(); viewLogin(); });
  $("#loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api("POST", "/api/login", { username: $("#lu").value, password: $("#lp").value });
      S.token = r.token; sessionStorage.setItem("erpTok", r.token); render();
    } catch (err) { const el = $("#lerr"); el.textContent = t("badLogin"); el.hidden = false; }
  });
  $("#lu").focus();
}

/* --------------------------------------------------------------------------------------------- shell */
const NAV = [
  ["navOverview", [["dashboard", "dashboard", "grid"], ["setup", "programSetup", "check"]]],
  ["navAccounting", [["accounts", "accounts", "tree"], ["journals", "journals", "book"], ["assets", "fixedAssets", "box"],
    ["depreciation", "depreciationRuns", "down"], ["closing", "yearEndClosing", "lock"]]],
  ["navTrade", [["sales", "salesInvoices", "receipt"], ["purchases", "purchaseInvoices", "cart"], ["payments", "receiptsPayments", "cash"],
    ["customers", "customers", "person"], ["suppliers", "suppliers", "truck"]]],
  ["navReports", [["ledger", "generalLedger", "ledger"], ["trial-balance", "trialBalance", "scale"], ["income", "incomeStatement", "chart"],
    ["balance-sheet", "balanceSheet", "sheet"], ["vat", "vatSummary", "percent"], ["aging", "agingReport", "clock"]]],
  ["navAdmin", [["settings", "companySettings", "building"], ["users", "users", "users", "manage_users"]]],
];

const NAV_ALIAS = { inv: "", pay: "payments", party: "", asset: "assets" };   // detail pages that belong to a list in the sidebar

function shell(section) {
  const c = S.company, fy = c.fy_start ? `${c.fy_start.slice(0, 4)}${c.fy_end.slice(0, 4) !== c.fy_start.slice(0, 4) ? "/" + c.fy_end.slice(0, 4) : ""}` : "";
  $("#app").innerHTML = `<a class="skip" href="#main">${t("skipToContent")}</a>
    <div class="layout">
      <aside class="side" aria-label="${esc(t("mainNav"))}">
        <div class="brand-row"><span class="brand-tile" aria-hidden="true">م</span><div><p class="brand-name">${t("appName")}</p><p class="brand-sub">MASAR ERP</p></div></div>
        <nav>${NAV.map(([g, items]) => {
          const list = items.filter((x) => !x[3] || S.user.permissions[x[3]]);
          return list.length ? `<p class="group" id="g-${g}">${t(g)}</p><ul aria-labelledby="g-${g}">${list.map(([k, label, ic]) =>
            `<li><a href="#/${k}" ${section === k ? 'aria-current="page"' : ""}>${icon(ic)}<span>${t(label)}</span></a></li>`).join("")}</ul>` : "";
        }).join("")}</nav>
        <div class="side-foot"><p class="group">${t("currentUser")}</p><p class="who">${esc(S.user.full_name)}</p>
          <p class="role">${t("role_" + S.user.role)}</p>
          <button class="side-btn" type="button" id="signOut">${icon("out")}<span>${t("signOut")}</span></button></div>
      </aside>
      <div class="col">
        <header class="top">
          <p class="top-meta">${c.name ? `<strong dir="auto">${esc(S.lang === "ar" ? c.name_ar || c.name : c.name)}</strong>` : `<a href="#/settings">${t("setupCompany")}</a>`}
            ${fy ? ` · ${t("fiscalYear")} ${iso(fy)}` : ""}${c.city ? ` · <span dir="auto">${esc(c.city)}</span>` : ""}</p>
          <div class="top-actions">
            <button class="btn" type="button" id="themeBtn" aria-label="${esc(t("toggleTheme"))}" title="${esc(t("toggleTheme"))}">${icon("moon")}</button>
            <button class="btn" type="button" id="langBtn" lang="${S.lang === "ar" ? "en" : "ar"}">${icon("globe")}${t("otherLang")}</button>
          </div>
        </header>
        <main id="main" class="main" tabindex="-1"></main>
      </div>
    </div>`;
  $("#signOut").addEventListener("click", () => signOut(false));
  $("#langBtn").addEventListener("click", () => { S.lang = S.lang === "ar" ? "en" : "ar"; localStorage.setItem("erpLang", S.lang); applyPrefs(); route(); });
  $("#themeBtn").addEventListener("click", () => {
    const dark = S.theme === "dark" || (S.theme === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
    S.theme = dark ? "light" : "dark"; localStorage.setItem("erpTheme", S.theme); applyPrefs(); route();
  });
  return $("#main");
}

async function render() {
  applyPrefs();
  if (!S.token) return viewLogin();
  try {
    if (!S.user) S.user = await api("GET", "/api/me");
    if (!S.company) S.company = await api("GET", "/api/company");
  } catch (e) { return; }
  route();
}

async function route() {
  const p = (location.hash.replace(/^#\/?/, "").split("?")[0] || "dashboard").split("/");
  const section = p[0];
  destroyCharts();
  const main = shell(NAV_ALIAS[section] || section);
  try {
    if (section === "accounts") await viewAccounts(main);
    else if (section === "journals") {
      if (p[1] === "new") await viewForm(main, null);
      else if (p[1] && p[2] === "edit") await viewForm(main, +p[1]);
      else if (p[1]) await viewJournal(main, +p[1]);
      else await viewJournals(main);
    } else if (section === "ledger") await viewLedger(main, p[1]);
    else if (section === "trial-balance") await viewTrial(main);
    else if (section === "income") await viewIncome(main);
    else if (section === "balance-sheet") await viewBalance(main);
    else if (section === "vat") await viewVat(main);
    else if (section === "settings") await viewSettings(main);
    else if (section === "closing") await viewClosing(main);
    else if (section === "users" && S.user.permissions.manage_users) await viewUsers(main);
    else if ((await routeTrade(section, p, main)) === false && (await routeAssets(section, p, main)) === false
      && (await routeSetup(section, p, main)) === false) await viewDashboard(main);
  } catch (e) { main.innerHTML = `<p class="err" role="alert">${esc(e.message)}</p>`; }
}

/* shared page pieces */
const head = (title, sub, right = "") => `<div class="head"><div><h1>${title}</h1>${sub ? `<p class="sub">${sub}</p>` : ""}</div>${right}</div>`;
const rangeForm = (r, extra = "") => `<form class="dates" id="rangeForm">${extra}
  <div class="field"><label for="rStart">${t("from")}</label><input id="rStart" type="date" value="${esc(r.start)}" required></div>
  <div class="field"><label for="rEnd">${t("to")}</label><input id="rEnd" type="date" value="${esc(r.end)}" required></div>
  <button class="btn" type="submit">${t("apply")}</button>
  <button class="btn" type="button" data-print aria-label="${esc(t("print"))}" title="${esc(t("print"))}">${icon("print")}</button></form>`;
function bindRange(onApply) {
  $("#rangeForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const s = $("#rStart").value, en = $("#rEnd").value, err = $("#rangeErr");
    if (s > en) { err.textContent = t("rangeInvalid"); err.hidden = false; $("#rEnd").setAttribute("aria-invalid", "true"); return; }
    S.range = { start: s, end: en }; onApply();
  });
  bindPrint();
}
function bindPrint() { $$("[data-print]").forEach((b) => b.addEventListener("click", () => window.print())); }
const rangeErr = `<p class="err" id="rangeErr" role="alert" hidden></p>`;
const basis = (from, to) => `<p class="note">${tf("basisPeriod", { from: `<span class="num">${esc(from)}</span>`, to: `<span class="num">${esc(to)}</span>` })}</p>`;
const badge = (status) => `<span class="badge ${status === "posted" ? "" : "draft"}">${t("st_" + status)}</span>`;
const empty = (k) => `<p class="empty">${t(k)}</p>`;

/* ------------------------------------------------------------------------------------------ dashboard */
async function viewDashboard(main) {
  const r = range();
  const [d, setup] = await Promise.all([api("GET", `/api/reports/dashboard?start=${r.start}&end=${r.end}`), api("GET", "/api/setup")]);
  const stat = (label, value) => `<div><dt>${t(label)}</dt><dd>${value}</dd></div>`;
  const kpi = (id, title, figure, stats) => `<section class="kpi" aria-labelledby="${id}"><h2 id="${id}">${t(title)}</h2>
    <div class="kpi-bot"><div class="figure">${num(figure, 0)}</div><dl>${stats.join("")}</dl></div></section>`;
  const maxExp = Math.max(0, ...d.expenses_by_account.map((x) => x.amount));
  main.innerHTML = `${head(t("dashboard"), t("dashboardSub"), rangeForm(r))}${rangeErr}
    ${setup.complete ? "" : `<p class="note" role="note">${t("setupBanner")} <a href="#/setup">${t("programSetup")}</a></p>`}
    ${d.drafts ? `<p class="note">${esc(tf("draftsExcluded", { n: d.drafts }))} · <a href="#/journals">${t("journals")}</a></p>` : ""}
    <div class="grid">
      ${kpi("k-rev", "revenue", d.revenue, [stat("entries", num(d.posted_entries, 0)), stat("period", `${iso(d.from.slice(5))} – ${iso(d.to.slice(5))}`)])}
      ${kpi("k-net", d.net_profit < 0 ? "netLoss" : "netProfit", d.net_profit, [stat("expenses", num(d.expenses, 0)), stat("margin", d.margin === null ? dash() : iso((d.margin * 100).toFixed(1) + "%"))])}
      ${kpi("k-cash", "cash", d.cash, [stat("balanceAt", iso(d.to)), stat("currency", esc(S.company.currency))])}
      ${kpi("k-ar", "receivables", d.receivables, [stat("payables", num(d.payables, 0)), stat("vatPayable", num(d.vat_payable, 0))])}
    </div>
    <div class="grid charts">
      <section class="panel" aria-labelledby="p-exp"><h2 id="p-exp">${t("expByAccount")}</h2>
        ${d.expenses_by_account.length ? d.expenses_by_account.map((x) => `<div class="prow"><div class="pline"><span>${esc(acctName(x))}</span>${num(x.amount)}</div>
          <div class="track" role="meter" aria-label="${esc(acctName(x))}" aria-valuemin="0" aria-valuemax="${esc(maxExp)}" aria-valuenow="${esc(x.amount)}"><div class="fill" style="width:${maxExp > 0 ? Math.max(0, (100 * x.amount) / maxExp) : 0}%"></div></div></div>`).join("")
          : empty("noPosted")}</section>
      <section class="panel" aria-labelledby="p-rve"><h2 id="p-rve">${t("revVsExp")}</h2>
        ${d.monthly.length ? `<div class="chart"><canvas id="chart" role="img" aria-label="${esc(t("revVsExp"))}"></canvas></div>
        <table class="sr-only"><caption>${t("revVsExp")}</caption><thead><tr><th scope="col">${t("month")}</th><th scope="col">${t("revenue")}</th><th scope="col">${t("expenses")}</th></tr></thead>
        <tbody>${d.monthly.map((m) => `<tr><td>${esc(m.month)}</td><td>${esc(fmt(m.revenue))}</td><td>${esc(fmt(m.expenses))}</td></tr>`).join("")}</tbody></table>` : empty("noPosted")}</section>
    </div>`;
  bindRange(() => route());
  if (window.Chart && d.monthly.length) {
    Chart.defaults.color = cssv("--color-text-muted"); Chart.defaults.font.family = cssv("--font");
    S.charts.push(new Chart($("#chart"), { type: "bar",
      data: { labels: d.monthly.map((m) => m.month), datasets: [
        { label: t("revenue"), data: d.monthly.map((m) => m.revenue), backgroundColor: cssv("--color-accent"), borderRadius: 6, maxBarThickness: 22 },
        { label: t("expenses"), data: d.monthly.map((m) => m.expenses), backgroundColor: cssv("--color-text"), borderRadius: 6, maxBarThickness: 22 }] },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
        plugins: { legend: { position: "bottom", rtl: S.lang === "ar" }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmt(c.raw)}` } } },
        scales: { x: { reverse: S.lang === "ar", grid: { display: false } }, y: { beginAtZero: true, position: S.lang === "ar" ? "right" : "left", grid: { color: cssv("--color-border") } } } } }));
  }
}

/* -------------------------------------------------------------------------------- chart of accounts */
const TYPES = ["asset", "liability", "equity", "revenue", "expense"];
const SUBS = ["cash", "receivable", "payable", "inventory", "vat_input", "vat_output", "cost_of_sales", "opening"];
async function viewAccounts(main) {
  const accts = await loadAccounts(true);
  const can = S.user.permissions.edit;
  main.innerHTML = `${head(t("accounts"), t("accountsSub"), can ? `<button class="btn" type="button" id="std">${t("loadStandard")}</button>` : "")}
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t("accounts")}</caption>
      <thead><tr><th scope="col">${t("code")}</th><th scope="col">${t("name")}</th><th scope="col">${t("type")}</th><th scope="col">${t("subtype")}</th><th scope="col"><span class="sr-only">${t("generalLedger")}</span></th></tr></thead>
      <tbody>${accts.length ? accts.map((a) => `<tr><td>${iso(a.code)}</td><td dir="auto">${esc(acctName(a))}</td><td>${t("type_" + a.type)}</td>
        <td>${a.subtype ? t("sub_" + a.subtype) : dash()}</td><td class="amt"><a href="#/ledger/${encodeURIComponent(a.code)}">${t("viewLedger")}</a></td></tr>`).join("")
        : `<tr><td colspan="5" class="empty">${t("noAccounts")}</td></tr>`}</tbody></table></section>
    ${can ? `<section class="panel" aria-labelledby="g-add"><h2 id="g-add">${t("addAccount")}</h2>
      <form id="accForm" class="form-grid">
        <div class="field"><label for="acCode">${t("code")}</label><input id="acCode" required maxlength="20" inputmode="numeric" pattern="[0-9]+" dir="ltr"></div>
        <div class="field"><label for="acName">${t("nameEn")}</label><input id="acName" required maxlength="120" dir="ltr"></div>
        <div class="field"><label for="acNameAr">${t("nameAr")}</label><input id="acNameAr" required maxlength="120" dir="rtl"></div>
        <div class="field"><label for="acType">${t("type")}</label><select id="acType">${TYPES.map((x) => `<option value="${x}">${t("type_" + x)}</option>`).join("")}</select></div>
        <div class="field"><label for="acSub">${t("subtype")}</label><select id="acSub"><option value="">—</option>${SUBS.map((x) => `<option value="${x}">${t("sub_" + x)}</option>`).join("")}</select></div>
        <div class="field end"><button class="btn primary" type="submit">${t("addAccount")}</button></div>
      </form></section>` : ""}`;
  const std = $("#std");
  if (std) std.addEventListener("click", wrap(async () => { const r = await api("POST", "/api/accounts/standard"); toast(tf("chartLoaded", { n: r.added })); route(); }));
  const f = $("#accForm");
  if (f) f.addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    await api("POST", "/api/accounts", { code: $("#acCode").value, name: $("#acName").value, name_ar: $("#acNameAr").value, type: $("#acType").value, subtype: $("#acSub").value || null });
    toast(t("accountAdded")); route();
  }));
}

/* ------------------------------------------------------------------------------------- journal list */
async function viewJournals(main) {
  const st = new URLSearchParams(location.hash.split("?")[1] || "").get("status") || "";
  const list = await api("GET", "/api/journals" + (st ? `?status=${st}` : ""));
  main.innerHTML = `${head(t("journals"), t("journalsSub"), S.user.permissions.edit ? `<a class="btn primary" href="#/journals/new">${icon("plus")}${t("newEntry")}</a>` : "")}
    <div class="filters" role="group" aria-label="${esc(t("status"))}">${["", "draft", "posted"].map((s) =>
      `<a class="chip" href="#/journals${s ? "?status=" + s : ""}" ${s === st ? 'aria-current="true"' : ""}>${t(s ? "st_" + s : "all")}</a>`).join("")}</div>
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t("journals")}</caption>
      <thead><tr><th scope="col">${t("number")}</th><th scope="col">${t("date")}</th><th scope="col">${t("description")}</th><th scope="col">${t("reference")}</th>
      <th scope="col" class="amt">${t("amount")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${list.length ? list.map((j) => `<tr><td><a href="#/journals/${j.id}">${num(j.number, 0)}</a></td><td>${iso(j.date)}</td>
        <td dir="auto">${esc(j.description)}</td><td dir="auto">${j.reference ? esc(j.reference) : dash()}</td>
        <td class="amt">${num(j.total)}</td><td>${badge(j.status)}</td></tr>`).join("")
        : `<tr><td colspan="6" class="empty">${t("noEntries")}</td></tr>`}</tbody></table></section>`;
}

/* ----------------------------------------------------------------------------------- journal detail */
async function viewJournal(main, jid) {
  const [j, hist] = await Promise.all([api("GET", `/api/journals/${jid}`), api("GET", `/api/journals/${jid}/history`)]);
  const can = S.user.permissions;
  const isPreparer = j.preparers.includes(S.user.username);
  const canPost = j.status === "draft" && can.post && !isPreparer;
  const canReverse = j.status === "posted" && can.edit && !j.reversed_by && !j.generated;
  const meta = [["date", iso(j.date)], ["reference", j.reference ? esc(j.reference) : dash()], ["createdBy", esc(j.created_by)],
    ["source", t("src_" + j.source)]];
  if (j.status === "posted") meta.push(["postedBy", `${esc(j.posted_by)} · ${iso((j.posted_at || "").slice(0, 10))}`]);
  const balanced = Math.abs(j.total_debit - j.total_credit) < 0.005;
  main.innerHTML = `<p><a href="#/journals">← ${t("allEntries")}</a></p>
    <div class="head"><div><p class="sub">${t("entry")} ${num(j.number, 0)}</p><h1 dir="auto">${esc(j.description)}</h1></div>
      <div class="actions">${badge(j.status)}
        ${j.status === "draft" && can.edit ? `<a class="btn" href="#/journals/${j.id}/edit">${t("editDraft")}</a>` : ""}
        ${canPost ? `<button class="btn primary" type="button" id="postBtn">${t("post")}</button>` : ""}
        ${canReverse ? `<button class="btn" type="button" id="revBtn">${t("reverse")}</button>` : ""}</div></div>
    ${j.status === "draft" && can.post && isPreparer ? `<p class="note" role="note">${t("sodNote")}</p>` : ""}
    ${j.document && j.document.kind !== "asset" ? `<p class="note">${t("fromDocument")} <a href="#/${j.document.kind === "invoice" ? "inv" : "pay"}/${j.document.id}">${docRef(j.document.type, j.document.number)}</a>${j.document.is_void ? ` (${t("voidOf")})` : ""} · ${t("correctFromDocument")}</p>` : ""}
    ${j.document && j.document.kind === "asset" ? `<p class="note">${t("fromAssetDisposal")} <a href="#/asset/${j.document.id}">${esc(j.document.number)}</a></p>` : ""}
    ${j.source === "depreciation" ? `<p class="note">${t("fromDepreciationRun")} <a href="#/depreciation">${t("depreciationRuns")}</a></p>` : ""}
    ${j.reverses ? `<p class="note">${t("reversesEntry")} <a href="#/journals/${j.reverses.id}">${num(j.reverses.number, 0)}</a></p>` : ""}
    ${j.reversed_by ? `<p class="note">${t("reversedByEntry")} <a href="#/journals/${j.reversed_by.id}">${num(j.reversed_by.number, 0)}</a> (${t("st_" + j.reversed_by.status)})</p>` : ""}
    <form class="dates" id="revForm" hidden><div class="field"><label for="revDate">${t("reversalDate")}</label><input id="revDate" type="date" required min="${esc(j.date)}" value="${esc(today() < j.date ? j.date : today())}"></div>
      <button class="btn primary" type="submit">${t("createReversal")}</button></form>
    <dl class="meta">${meta.map(([k, v]) => `<div class="meta-card"><dt>${t(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>
    <section class="panel table-panel"><table class="table"><caption><h2>${t("lines")}</h2></caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col">${t("description")}</th><th scope="col" class="amt">${t("debit")}</th><th scope="col" class="amt">${t("credit")}</th></tr></thead>
      <tbody>${j.lines.map((l) => `<tr><td><span class="code">${iso(l.account_code)}</span> ${esc(acctName(l))}</td><td class="muted" dir="auto">${esc(l.description || "")}</td>
        <td class="amt">${l.debit ? num(l.debit) : dash()}</td><td class="amt">${l.credit ? num(l.credit) : dash()}</td></tr>`).join("")}</tbody>
      <tfoot><tr><td colspan="2">${t("total")} ${balanced ? "" : `<span class="badge danger">${t("notBalanced")}</span>`}</td>
        <td class="amt">${num(j.total_debit)}</td><td class="amt">${num(j.total_credit)}</td></tr></tfoot></table></section>
    <div class="grid">
      <section class="panel" aria-labelledby="g-exp"><h2 id="g-exp">${t("explanation")}</h2>
        <p class="help" id="g-exp-h">${t("explanationHelp")}</p>
        <textarea id="expl" aria-labelledby="g-exp" aria-describedby="g-exp-h" maxlength="4000" placeholder="${esc(t("explanationPh"))}" ${can.edit ? "" : "disabled"}>${esc(j.explanation || "")}</textarea>
        ${j.explanation_by ? `<p class="help">${esc(j.explanation_by)} · ${iso(j.explanation_at.slice(0, 10))}</p>` : ""}
        ${can.edit ? `<button class="btn primary" type="button" id="saveExpl">${t("saveExplanation")}</button>` : ""}</section>
      <section class="panel" aria-labelledby="g-att"><h2 id="g-att">${t("attachments")}${icon("clip", "ico title-ico")}</h2>
        <p class="help">${t("attachHelp")}</p>
        <ul class="files">${j.attachments.length ? j.attachments.map((a) => `<li><a href="#" data-att="${a.id}" dir="auto">${esc(a.original_name)}</a>
          <span class="help">${esc(a.uploaded_by)} · ${iso(a.uploaded_at.slice(0, 10))}</span></li>`).join("") : `<li class="empty">${t("noAttachments")}</li>`}</ul>
        ${can.edit ? `<label class="btn upload">${icon("up")}<span>${t("upload")}</span><input type="file" id="file" class="sr-only" accept="application/pdf,image/png,image/jpeg"></label>` : ""}</section>
    </div>
    <section class="panel table-panel"><table class="table"><caption><h2>${t("history")}</h2></caption>
      <thead><tr><th scope="col">${t("when")}</th><th scope="col">${t("user")}</th><th scope="col">${t("action")}</th></tr></thead>
      <tbody>${hist.map((h) => `<tr><td>${iso(h.ts.slice(0, 16).replace("T", " "))}</td><td>${esc(h.user)}</td><td>${t("act_" + h.action)}</td></tr>`).join("")}</tbody></table></section>`;
  const post = $("#postBtn");
  if (post) post.addEventListener("click", wrap(async () => {
    if (!confirm(t("postConfirm"))) return;
    await api("POST", `/api/journals/${jid}/post`); toast(t("posted")); route();
  }));
  const rev = $("#revBtn");
  if (rev) rev.addEventListener("click", () => { $("#revForm").hidden = false; $("#revDate").focus(); });
  const rf = $("#revForm");
  rf.addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    const r = await api("POST", `/api/journals/${jid}/reverse`, { date: $("#revDate").value });
    toast(t("reversalCreated")); location.hash = `#/journals/${r.id}`;
  }));
  const se = $("#saveExpl");
  if (se) se.addEventListener("click", wrap(async () => { await api("PUT", `/api/journals/${jid}/explanation`, { text: $("#expl").value }); toast(t("saved")); route(); }));
  const fi = $("#file");
  if (fi) fi.addEventListener("change", wrap(async () => {
    if (!fi.files.length) return;
    const fd = new FormData(); fd.append("file", fi.files[0]);
    await api("POST", `/api/journals/${jid}/attachments`, fd); toast(t("attached")); route();
  }));
  $$("[data-att]", main).forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); download(`/api/attachments/${a.dataset.att}`); }));
}

/* ---------------------------------------------------------------------------------- new / edit entry */
async function viewForm(main, jid) {
  const accts = await loadAccounts(true);
  const j = jid ? await api("GET", `/api/journals/${jid}`) : null;
  if (j && j.status !== "draft") { location.hash = `#/journals/${jid}`; return; }
  if (!accts.length) {
    main.innerHTML = `${head(t("newEntry"))}<section class="panel">${empty("noAccounts")}<a class="btn" href="#/accounts">${t("accounts")}</a></section>`;
    return;
  }
  const lines = j ? j.lines.map((l) => ({ ...l })) : [{}, {}];
  const opts = (sel) => `<option value="">${t("choose")}</option>` + accts.map((a) => `<option value="${esc(a.code)}" ${a.code === sel ? "selected" : ""}>${esc(a.code)} · ${esc(acctName(a))}</option>`).join("");
  const row = (l, i) => `<tr data-i="${i}">
    <td><select aria-label="${esc(t("account"))} ${i + 1}" data-k="account_code" required>${opts(l.account_code)}</select></td>
    <td><input aria-label="${esc(t("description"))} ${i + 1}" data-k="description" maxlength="300" value="${esc(l.description || "")}" dir="auto"></td>
    <td class="amt"><input aria-label="${esc(t("debit"))} ${i + 1}" data-k="debit" type="number" min="0" step="0.01" inputmode="decimal" value="${l.debit ? esc(l.debit) : ""}"></td>
    <td class="amt"><input aria-label="${esc(t("credit"))} ${i + 1}" data-k="credit" type="number" min="0" step="0.01" inputmode="decimal" value="${l.credit ? esc(l.credit) : ""}"></td>
    <td><button type="button" class="icon-btn" data-rm="${i}" aria-label="${esc(t("removeLine"))} ${i + 1}">${icon("x")}</button></td></tr>`;
  main.innerHTML = `<p><a href="#/journals${jid ? "/" + jid : ""}">← ${t(jid ? "cancel" : "allEntries")}</a></p>
    ${head(t(jid ? "editDraft" : "newEntry"), t("formSub"))}
    <form id="jForm" novalidate>
      <div class="form-grid four">
        <div class="field"><label for="jfDate">${t("date")}</label><input id="jfDate" type="date" required value="${esc(j ? j.date : today())}"></div>
        <div class="field span2"><label for="jfDesc">${t("description")}</label><input id="jfDesc" required maxlength="300" dir="auto" value="${esc(j ? j.description : "")}"></div>
        <div class="field"><label for="jfRef">${t("reference")}</label><input id="jfRef" maxlength="100" dir="auto" value="${esc(j ? j.reference || "" : "")}"></div>
      </div>
      <section class="panel table-panel"><table class="table edit"><caption><h2>${t("lines")}</h2></caption>
        <thead><tr><th scope="col">${t("account")}</th><th scope="col">${t("description")}</th><th scope="col" class="amt">${t("debit")}</th><th scope="col" class="amt">${t("credit")}</th><th><span class="sr-only">${t("removeLine")}</span></th></tr></thead>
        <tbody id="jfLines"></tbody>
        <tfoot><tr><td><button type="button" class="btn" id="jfAdd">${icon("plus")}${t("addLine")}</button></td><td id="jfBal" aria-live="polite"></td>
          <td class="amt" id="jfTd"></td><td class="amt" id="jfTc"></td><td></td></tr></tfoot></table></section>
      <p class="err" id="jfErr" role="alert" hidden></p>
      <div class="actions"><button class="btn primary" type="submit">${t("saveDraft")}</button></div>
    </form>`;
  const read = () => $$("#jfLines tr").forEach((tr) => {
    const l = lines[+tr.dataset.i];
    $$("[data-k]", tr).forEach((el) => { l[el.dataset.k] = el.dataset.k === "debit" || el.dataset.k === "credit" ? (el.value === "" ? 0 : +el.value) : el.value; });
  });
  const totals = () => {
    read();
    const td = lines.reduce((s, l) => s + (+l.debit || 0), 0), tc = lines.reduce((s, l) => s + (+l.credit || 0), 0), diff = Math.round((td - tc) * 100) / 100;
    $("#jfTd").innerHTML = num(td); $("#jfTc").innerHTML = num(tc);
    $("#jfBal").innerHTML = Math.abs(diff) < 0.005 && td > 0 ? `<span class="badge">${t("balanced")}</span>`
      : `<span class="badge danger">${t("notBalanced")}</span> ${t("difference")} ${num(diff)}`;
    return { diff };
  };
  const draw = () => {
    $("#jfLines").innerHTML = lines.map(row).join("");
    $$("#jfLines input, #jfLines select").forEach((el) => el.addEventListener("input", totals));
    $$("[data-rm]").forEach((b) => b.addEventListener("click", () => { read(); if (lines.length > 2) { lines.splice(+b.dataset.rm, 1); draw(); } }));
    totals();
  };
  draw();
  $("#jfAdd").addEventListener("click", () => { read(); lines.push({}); draw(); $("#jfLines tr:last-child select").focus(); });
  $("#jForm").addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    const { diff } = totals(), err = $("#jfErr");
    const problem = !$("#jfDate").value ? "needDate" : !$("#jfDesc").value.trim() ? "needDesc"
      : lines.length < 2 ? "needTwoLines" : lines.some((l) => !l.account_code) ? "needAccount"
      : lines.some((l) => (+l.debit > 0) === (+l.credit > 0) || +l.debit < 0 || +l.credit < 0) ? "oneSide"
      : Math.abs(diff) >= 0.005 ? "unbalanced" : null;
    if (problem) { err.textContent = t(problem); err.hidden = false; return; }
    err.hidden = true;
    const body = { date: $("#jfDate").value, description: $("#jfDesc").value, reference: $("#jfRef").value || null,
      lines: lines.map((l) => ({ account_code: l.account_code, description: l.description || null, debit: +l.debit || 0, credit: +l.credit || 0 })) };
    const r = jid ? await api("PUT", `/api/journals/${jid}`, body) : await api("POST", "/api/journals", body);
    toast(t("draftSaved")); location.hash = `#/journals/${r.id}`;
  }));
}

/* ------------------------------------------------------------------------------------------ reports */
async function viewLedger(main, code) {
  const accts = await loadAccounts(true), r = range();
  code = code ? decodeURIComponent(code) : (accts[0] && accts[0].code);
  const pick = `<div class="field"><label for="rAcct">${t("account")}</label><select id="rAcct">${accts.map((a) =>
    `<option value="${esc(a.code)}" ${a.code === code ? "selected" : ""}>${esc(a.code)} · ${esc(acctName(a))}</option>`).join("")}</select></div>`;
  if (!code) { main.innerHTML = `${head(t("generalLedger"), t("ledgerSub"))}<section class="panel">${empty("noAccounts")}</section>`; return; }
  const s = await api("GET", `/api/reports/ledger?account=${encodeURIComponent(code)}&start=${r.start}&end=${r.end}`);
  const side = (v) => (Math.abs(v) < 0.005 ? num(0) : `${num(Math.abs(v))} <span class="drcr">${t(v > 0 ? "dr" : "cr")}</span>`);
  main.innerHTML = `${head(t("generalLedger"), t("ledgerSub"), rangeForm(r, pick))}${rangeErr}${basis(s.from, s.to)}
    <section class="panel table-panel"><table class="table"><caption><h2><span class="code">${iso(s.account.code)}</span> ${esc(acctName(s.account))}</h2></caption>
      <thead><tr><th scope="col">${t("date")}</th><th scope="col">${t("number")}</th><th scope="col">${t("description")}</th>
        <th scope="col" class="amt">${t("debit")}</th><th scope="col" class="amt">${t("credit")}</th><th scope="col" class="amt">${t("balance")}</th></tr></thead>
      <tbody><tr class="sum"><td colspan="5">${t("openingBalance")}</td><td class="amt">${side(s.opening)}</td></tr>
        ${s.lines.map((l) => `<tr><td>${iso(l.date)}</td><td><a href="#/journals/${l.journal_id}">${num(l.number, 0)}</a></td><td dir="auto">${esc(l.description)}</td>
          <td class="amt">${l.debit ? num(l.debit) : dash()}</td><td class="amt">${l.credit ? num(l.credit) : dash()}</td><td class="amt">${side(l.balance)}</td></tr>`).join("")
          || `<tr><td colspan="6" class="empty">${t("noMovement")}</td></tr>`}</tbody>
      <tfoot><tr><td colspan="3">${t("closingBalance")}</td><td class="amt">${num(s.total_debit)}</td><td class="amt">${num(s.total_credit)}</td><td class="amt">${side(s.closing)}</td></tr></tfoot></table></section>`;
  bindRange(() => { location.hash = `#/ledger/${encodeURIComponent($("#rAcct").value)}`; route(); });
  $("#rAcct").addEventListener("change", () => { location.hash = `#/ledger/${encodeURIComponent($("#rAcct").value)}`; });
}

async function viewTrial(main) {
  const r = range(), pre = S.tbBeforeClosing === true;
  const d = await api("GET", `/api/reports/trial-balance?start=${r.start}&end=${r.end}${pre ? "&before_closing=true" : ""}`);
  const cols = ["opening_debit", "opening_credit", "debit", "credit", "closing_debit", "closing_credit"];
  const cell = (v) => `<td class="amt">${v ? num(v) : dash()}</td>`;
  main.innerHTML = `${head(t("trialBalance"), t("trialSub"), rangeForm(r))}${rangeErr}${basis(d.from, d.to)}
    <label class="check"><input type="checkbox" id="tbPre" ${pre ? "checked" : ""}> ${t("beforeClosing")}</label>
    ${d.balanced ? "" : `<p class="err" role="alert">${t("tbNotBalanced")}</p>`}
    <section class="panel table-panel"><table class="table tb"><caption class="sr-only">${t("trialBalance")}</caption>
      <thead><tr><th scope="col" rowspan="2">${t("account")}</th><th scope="colgroup" colspan="2" class="amt">${t("opening")}</th><th scope="colgroup" colspan="2" class="amt">${t("movement")}</th><th scope="colgroup" colspan="2" class="amt">${t("closing")}</th></tr>
        <tr>${["debit", "credit", "debit", "credit", "debit", "credit"].map((k) => `<th scope="col" class="amt">${t(k)}</th>`).join("")}</tr></thead>
      <tbody>${d.rows.length ? d.rows.map((x) => `<tr><td><a href="#/ledger/${encodeURIComponent(x.code)}"><span class="code">${iso(x.code)}</span></a> ${esc(acctName(x))}</td>${cols.map((k) => cell(x[k])).join("")}</tr>`).join("")
        : `<tr><td colspan="7" class="empty">${t("noPosted")}</td></tr>`}</tbody>
      <tfoot><tr><td>${t("total")}</td>${cols.map((k) => `<td class="amt">${num(d.totals[k])}</td>`).join("")}</tr></tfoot></table></section>`;
  bindRange(() => route());
  $("#tbPre").addEventListener("change", (e) => { S.tbBeforeClosing = e.target.checked; route(); });
}

const stmtRows = (rows) => rows.map((x) => `<tr><td><span class="code">${iso(x.code)}</span> ${esc(acctName(x))}</td><td class="amt">${num(x.amount)}</td></tr>`).join("");
const stmtSum = (label, v, strong) => `<tr class="${strong ? "grand" : "sum"}"><th scope="row">${t(label)}</th><td class="amt">${num(v)}</td></tr>`;
const stmtHead = (label) => `<tr class="sec"><th scope="rowgroup" colspan="2">${t(label)}</th></tr>`;

async function viewIncome(main) {
  const r = range(), d = await api("GET", `/api/reports/income-statement?start=${r.start}&end=${r.end}`);
  main.innerHTML = `${head(t("incomeStatement"), t("incomeSub"), rangeForm(r))}${rangeErr}${basis(d.from, d.to)}
    <section class="panel table-panel stmt"><table class="table"><caption class="sr-only">${t("incomeStatement")}</caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col" class="amt">${t("amount")} (${esc(S.company.currency)})</th></tr></thead>
      <tbody>${stmtHead("revenue")}${stmtRows(d.revenue)}${stmtSum("totalRevenue", d.total_revenue)}
        ${stmtHead("costOfSales")}${stmtRows(d.cost_of_sales)}${stmtSum("totalCostOfSales", d.total_cost_of_sales)}
        ${stmtSum("grossProfit", d.gross_profit, true)}
        ${stmtHead("operatingExpenses")}${stmtRows(d.expenses)}${stmtSum("totalExpenses", d.total_expenses)}</tbody>
      <tfoot><tr><th scope="row">${t(d.net_profit < 0 ? "netLoss" : "netProfit")}</th><td class="amt">${num(d.net_profit)}</td></tr>
        <tr><th scope="row">${t("netMargin")}</th><td class="amt">${d.net_margin === null ? dash() : iso((d.net_margin * 100).toFixed(1) + "%")}</td></tr></tfoot></table></section>`;
  bindRange(() => route());
}

async function viewBalance(main) {
  const r = range(), d = await api("GET", `/api/reports/balance-sheet?as_of=${r.end}`);
  main.innerHTML = `${head(t("balanceSheet"), t("balanceSub"), `<form class="dates" id="rangeForm"><div class="field"><label for="rEnd">${t("asOf")}</label><input id="rEnd" type="date" value="${esc(r.end)}" required></div>
      <input id="rStart" type="hidden" value="${esc(r.start)}"><button class="btn" type="submit">${t("apply")}</button>
      <button class="btn" type="button" data-print aria-label="${esc(t("print"))}" title="${esc(t("print"))}">${icon("print")}</button></form>`)}${rangeErr}
    <p class="note">${tf("basisAsOf", { d: `<span class="num">${esc(d.as_of)}</span>` })}</p>
    ${d.balanced ? "" : `<p class="err" role="alert">${t("bsNotBalanced")}</p>`}
    <section class="panel table-panel stmt"><table class="table"><caption class="sr-only">${t("balanceSheet")}</caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col" class="amt">${t("amount")} (${esc(S.company.currency)})</th></tr></thead>
      <tbody>${stmtHead("assets")}${stmtRows(d.assets)}${stmtSum("totalAssets", d.total_assets, true)}
        ${stmtHead("liabilities")}${stmtRows(d.liabilities)}${stmtSum("totalLiabilities", d.total_liabilities)}
        ${stmtHead("equity")}${stmtRows(d.equity)}
        <tr><td>${t("profitCurrentYear")}</td><td class="amt">${num(d.profit_current_year)}</td></tr>
        ${Math.abs(d.profit_prior_unclosed) >= 0.005 ? `<tr><td>${t("profitPriorUnclosed")}</td><td class="amt">${num(d.profit_prior_unclosed)}</td></tr>` : ""}
        ${stmtSum("totalEquity", d.total_equity)}</tbody>
      <tfoot><tr><th scope="row">${t("totalLiabilitiesEquity")}</th><td class="amt">${num(d.total_liabilities_equity)}</td></tr></tfoot></table></section>
    ${Math.abs(d.profit_prior_unclosed) >= 0.005 ? `<p class="help">${t("noClosingNote")}</p>` : ""}`;
  $("#rangeForm").addEventListener("submit", (e) => { e.preventDefault(); S.range = { start: range().start, end: $("#rEnd").value }; route(); });
  bindPrint();
}

async function viewVat(main) {
  const r = range(), d = await api("GET", `/api/reports/vat?start=${r.start}&end=${r.end}`);
  main.innerHTML = `${head(t("vatSummary"), t("vatSub"), rangeForm(r))}${rangeErr}${basis(d.from, d.to)}
    <p class="note" role="note">${t("vatNotReturn")}</p>
    ${d.has_vat_accounts ? "" : `<p class="err" role="alert">${t("noVatAccounts")}</p>`}
    <div class="meta">
      <div class="meta-card"><dt>${t("outputVat")}</dt><dd>${num(d.output_vat)}</dd></div>
      <div class="meta-card"><dt>${t("inputVat")}</dt><dd>${num(d.input_vat)}</dd></div>
      <div class="meta-card"><dt>${t(d.net_vat < 0 ? "netVatRefund" : "netVatPayable")}</dt><dd>${num(Math.abs(d.net_vat))}</dd></div>
    </div>
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t("vatSummary")}</caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col">${t("subtype")}</th><th scope="col" class="amt">${t("amount")}</th></tr></thead>
      <tbody>${d.accounts.length ? d.accounts.map((x) => `<tr><td><a href="#/ledger/${encodeURIComponent(x.code)}"><span class="code">${iso(x.code)}</span></a> ${esc(acctName(x))}</td>
        <td>${t("sub_" + x.subtype)}</td><td class="amt">${num(x.amount)}</td></tr>`).join("") : `<tr><td colspan="3" class="empty">${t("noMovement")}</td></tr>`}</tbody></table></section>`;
  bindRange(() => route());
}

/* ---------------------------------------------------------------------------------- year-end closing */
async function viewClosing(main) {
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  const qs = ["fy_start", "fy_end", "equity_account"].filter((k) => q.get(k)).map((k) => `${k}=${encodeURIComponent(q.get(k))}`).join("&");
  const [pv, hist] = await Promise.all([api("GET", "/api/closing" + (qs ? "?" + qs : "")), api("GET", "/api/closing/history")]);
  const can = S.user.permissions, pending = pv.pending;
  const mine = pending && pending.requested_by === S.user.username;
  const blocker = (b) => {
    const link = { draft_entries: "#/journals?status=draft", draft_invoices: "#/sales?status=draft", draft_payments: "#/payments", pending_voids: "#/payments",
      pending_depreciation: "#/depreciation", depreciation_due: "#/depreciation", pending_disposals: "#/assets" }[b.code];
    const text = tf("blk_" + b.code, { n: b.count ?? "", d: `<span class="num">${esc(b.date || "")}</span>`, a: b.amount !== undefined ? fmt(b.amount) : "" });
    return `<li>${text}${link ? ` · <a href="${link}">${t("open")}</a>` : ""}</li>`;
  };
  const canRequest = can.edit && !pending && pv.blockers.length === 0 && pv.equity_ok;
  main.innerHTML = `${head(t("yearEndClosing"), t("closingSub"))}
    ${pv.locked_until ? `<p class="note">${tf("lockedUntil", { d: `<span class="num">${esc(pv.locked_until)}</span>` })}</p>` : ""}
    ${pending ? `<section class="panel" aria-labelledby="cl-p"><h2 id="cl-p">${t("closingPending")}</h2>
        <p>${tf("closingPendingLine", { user: esc(pending.requested_by), from: `<span class="num">${esc(pending.fy_start)}</span>`, to: `<span class="num">${esc(pending.fy_end)}</span>`, acct: `<span class="num">${esc(pending.equity_account)}</span>` })}</p>
        ${mine && can.post ? `<p class="note" role="note">${t("closingSodNote")}</p>` : ""}
        <div class="actions">${can.post && !mine ? `<button class="btn primary" type="button" id="clOk">${t("approveClosing")}</button>` : ""}
          ${can.edit ? `<button class="btn" type="button" id="clNo">${t("withdrawClosing")}</button>` : ""}</div></section>` : ""}
    <section class="panel" aria-labelledby="cl-y"><h2 id="cl-y">${t("yearToClose")}</h2>
      <form id="clForm" class="form-grid" novalidate>
        <div class="field"><label for="clS">${t("fyStart")}</label><input id="clS" type="date" required value="${esc(pv.fy_start)}"></div>
        <div class="field"><label for="clE">${t("fyEnd")}</label><input id="clE" type="date" required value="${esc(pv.fy_end)}"></div>
        <div class="field"><label for="clEq">${t("retainedAccount")}</label><select id="clEq">${pv.equity_accounts.map((a) => `<option value="${esc(a.code)}" ${a.code === pv.equity_account ? "selected" : ""}>${esc(a.code)} · ${esc(acctName(a))}</option>`).join("")}</select></div>
        <div class="field end"><button class="btn" type="submit">${t("apply")}</button></div></form>
      ${pv.blockers.length ? `<h3>${t("closingChecks")}</h3><ul class="checks">${pv.blockers.map(blocker).join("")}</ul>` : `<p><span class="badge">${t("readyToClose")}</span></p>`}
      ${pv.equity_accounts.length ? "" : `<p class="err" role="alert">${t("noEquityAccount")}</p>`}</section>
    <section class="panel table-panel"><table class="table"><caption><h2>${t("closingEntryPreview")}</h2></caption>
      <thead><tr><th scope="col">${t("account")}</th><th scope="col" class="amt">${t("debit")}</th><th scope="col" class="amt">${t("credit")}</th></tr></thead>
      <tbody>${pv.lines.length ? pv.lines.map((l) => `<tr><td><span class="code">${iso(l.account_code)}</span> ${esc(acctName(l))}</td>
        <td class="amt">${l.debit ? num(l.debit) : dash()}</td><td class="amt">${l.credit ? num(l.credit) : dash()}</td></tr>`).join("") : `<tr><td colspan="3" class="empty">${t("nothingToClose")}</td></tr>`}</tbody>
      <tfoot><tr class="sum"><th scope="row">${t("revenue")}</th><td class="amt" colspan="2">${num(pv.revenue)}</td></tr>
        <tr class="sum"><th scope="row">${t("expenses")}</th><td class="amt" colspan="2">${num(pv.expenses)}</td></tr>
        <tr class="grand"><th scope="row">${t(pv.net_profit < 0 ? "netLoss" : "netProfit")}</th><td class="amt" colspan="2">${num(pv.net_profit)}</td></tr></tfoot></table></section>
    <p class="help">${t("closingHelp")}</p>
    ${can.edit ? `<div class="actions"><button class="btn primary" type="button" id="clReq" ${canRequest ? "" : "disabled"}>${t("requestClosing")}</button></div>` : ""}
    <section class="panel table-panel"><table class="table"><caption><h2>${t("closedYears")}</h2></caption>
      <thead><tr><th scope="col">${t("period")}</th><th scope="col">${t("status")}</th><th scope="col" class="amt">${t("netProfit")}</th><th scope="col">${t("requestedBy")}</th><th scope="col">${t("approvedBy")}</th><th scope="col">${t("journalEntry")}</th></tr></thead>
      <tbody>${hist.length ? hist.map((h) => `<tr><td>${iso(h.fy_start)} – ${iso(h.fy_end)}</td><td>${t("cl_" + h.status)}</td><td class="amt">${h.net_profit === null ? dash() : num(h.net_profit)}</td>
        <td>${esc(h.requested_by)}</td><td>${h.approved_by ? esc(h.approved_by) : dash()}</td><td>${h.journal_id ? `<a href="#/journals/${h.journal_id}">${num(h.journal_number, 0)}</a>` : dash()}</td></tr>`).join("")
        : `<tr><td colspan="6" class="empty">${t("noClosings")}</td></tr>`}</tbody></table></section>`;
  $("#clForm").addEventListener("submit", (e) => {
    e.preventDefault();
    history.replaceState(null, "", `#/closing?fy_start=${$("#clS").value}&fy_end=${$("#clE").value}&equity_account=${encodeURIComponent($("#clEq").value)}`);
    route();
  });
  const req = $("#clReq");
  if (req) req.addEventListener("click", wrap(async () => {
    await api("POST", "/api/closing", { fy_start: pv.fy_start, fy_end: pv.fy_end, equity_account: $("#clEq").value }); toast(t("closingRequested")); route();
  }));
  const ok = $("#clOk");
  if (ok) ok.addEventListener("click", wrap(async () => {
    if (!confirm(t("closingConfirm"))) return;
    await api("POST", `/api/closing/${pending.id}/approve`); S.company = await api("GET", "/api/company"); S.range = null;
    toast(t("yearClosed")); history.replaceState(null, "", "#/closing"); route();   // same address: render again by hand
  }));
  const no = $("#clNo");
  if (no) no.addEventListener("click", wrap(async () => { await api("DELETE", `/api/closing/${pending.id}`); toast(t("closingWithdrawn")); route(); }));
}

/* ------------------------------------------------------------------------------------------- admin */
async function viewSettings(main) {
  const c = await api("GET", "/api/company"), can = S.user.permissions.settings, dis = can ? "" : "disabled";
  main.innerHTML = `${head(t("companySettings"), t("settingsSub"))}
    <section class="panel"><form id="coForm" class="form-grid" novalidate>
      <div class="field span2"><label for="coNameAr">${t("companyNameAr")}</label><input id="coNameAr" required maxlength="200" dir="rtl" value="${esc(c.name_ar || "")}" ${dis}></div>
      <div class="field span2"><label for="coName">${t("companyNameEn")}</label><input id="coName" required maxlength="200" dir="ltr" value="${esc(c.name || "")}" ${dis}></div>
      <div class="field"><label for="coVat">${t("vatNumber")}</label><input id="coVat" inputmode="numeric" maxlength="15" pattern="3[0-9]{13}3" dir="ltr" aria-describedby="coVatH" value="${esc(c.vat_number || "")}" ${dis}>
        <span class="help" id="coVatH">${t("vatNumberHelp")}</span></div>
      <div class="field"><label for="coCr">${t("crNumber")}</label><input id="coCr" inputmode="numeric" maxlength="10" dir="ltr" value="${esc(c.cr_number || "")}" ${dis}></div>
      <div class="field"><label for="coCity">${t("city")}</label><input id="coCity" maxlength="80" dir="auto" value="${esc(c.city || "")}" ${dis}></div>
      <div class="field"><label for="coCur">${t("currency")}</label><input id="coCur" value="${esc(c.currency)}" disabled></div>
      <div class="field"><label for="coFs">${t("fyStart")}</label><input id="coFs" type="date" required value="${esc(c.fy_start || "")}" ${dis}></div>
      <div class="field"><label for="coFe">${t("fyEnd")}</label><input id="coFe" type="date" required value="${esc(c.fy_end || "")}" ${dis}></div>
      ${can ? `<div class="field end"><button class="btn primary" type="submit">${t("save")}</button></div>` : ""}
    </form>${can ? "" : `<p class="help">${t("adminOnly")}</p>`}
    ${c.updated_by ? `<p class="help">${t("lastUpdated")}: ${esc(c.updated_by)} · ${iso(c.updated_at.slice(0, 10))}</p>` : ""}</section>`;
  const f = $("#coForm");
  if (can) f.addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    S.company = await api("PUT", "/api/company", { name: $("#coName").value, name_ar: $("#coNameAr").value, vat_number: $("#coVat").value || null,
      cr_number: $("#coCr").value || null, city: $("#coCity").value || null, fy_start: $("#coFs").value, fy_end: $("#coFe").value });
    S.range = null; toast(t("saved")); route();
  }));
}

const ROLES = ["viewer", "accountant", "financial_manager", "admin"];
async function viewUsers(main) {
  const list = await api("GET", "/api/users");
  main.innerHTML = `${head(t("users"), t("usersSub"))}
    <section class="panel table-panel"><table class="table"><caption class="sr-only">${t("users")}</caption>
      <thead><tr><th scope="col">${t("username")}</th><th scope="col">${t("fullName")}</th><th scope="col">${t("role")}</th><th scope="col">${t("status")}</th></tr></thead>
      <tbody>${list.map((u) => `<tr><td dir="ltr">${esc(u.username)}</td><td dir="auto">${esc(u.full_name)}</td>
        <td>${u.id === S.user.id ? t("role_" + u.role) : `<select data-role="${u.id}" aria-label="${esc(t("role"))} ${esc(u.username)}">${ROLES.map((r) => `<option value="${r}" ${r === u.role ? "selected" : ""}>${t("role_" + r)}</option>`).join("")}</select>`}</td>
        <td>${u.id === S.user.id ? t("active") : `<label class="check"><input type="checkbox" data-active="${u.id}" ${u.active ? "checked" : ""}> ${t("active")}</label>`}</td></tr>`).join("")}</tbody></table></section>
    <section class="panel" aria-labelledby="u-add"><h2 id="u-add">${t("addUser")}</h2>
      <form id="uForm" class="form-grid">
        <div class="field"><label for="uName">${t("username")}</label><input id="uName" required maxlength="40" pattern="[A-Za-z0-9_.\\-]+" dir="ltr" autocomplete="off"></div>
        <div class="field"><label for="uFull">${t("fullName")}</label><input id="uFull" required maxlength="120" dir="auto"></div>
        <div class="field"><label for="uPw">${t("password")}</label><input id="uPw" type="password" required minlength="8" autocomplete="new-password" dir="ltr" aria-describedby="uPwH"><span class="help" id="uPwH">${t("passwordHelp")}</span></div>
        <div class="field"><label for="uRole">${t("role")}</label><select id="uRole">${ROLES.map((r) => `<option value="${r}" ${r === "accountant" ? "selected" : ""}>${t("role_" + r)}</option>`).join("")}</select></div>
        <div class="field end"><button class="btn primary" type="submit">${t("addUser")}</button></div>
      </form><p class="help">${t("rolesHelp")}</p></section>`;
  $$("[data-role]").forEach((s) => s.addEventListener("change", wrap(async () => { await api("PUT", `/api/users/${s.dataset.role}`, { role: s.value }); toast(t("saved")); })));
  $$("[data-active]").forEach((c) => c.addEventListener("change", wrap(async () => { await api("PUT", `/api/users/${c.dataset.active}`, { active: c.checked }); toast(t("saved")); })));
  $("#uForm").addEventListener("submit", wrap(async (e) => {
    e.preventDefault();
    await api("POST", "/api/users", { username: $("#uName").value, full_name: $("#uFull").value, password: $("#uPw").value, role: $("#uRole").value });
    toast(t("userAdded")); route();
  }));
}

window.addEventListener("hashchange", () => { if (S.token && S.user) route(); });
document.addEventListener("DOMContentLoaded", render);
