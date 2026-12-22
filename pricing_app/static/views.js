/* Dashboard, clients, assessment, pricing and quotation screens. */
'use strict';
let ME, META;
const can = (...p) => p.every(x => ME.permissions.includes(x));
const go = h => { location.hash === h ? render() : location.hash = h; };
const QS = { draft: '', pending_approval: 'warn', approved: 'ok', sent: '', accepted: 'ok', rejected: 'bad', superseded: 'bad' };
const quoteTag = s => `<span class="tag ${QS[s]}">${t('q_' + s)}</span>`;
const statusTag = s => `<span class="tag ${s === 'active' || s === 'contract_signed' ? 'ok' : s === 'quote_pending' || s === 'on_hold' ? 'warn' : s === 'closed' ? 'bad' : ''}">${esc(L(META.statuses[s]))}</span>`;
const isolate = s => /^\d/.test(s) ? `\u2066${s}\u2069` : s; // canvas text: keeps “200–499” in order inside Arabic
const page = (title, sub, acts, body) => `<div class="head"><div><h1>${esc(title)}</h1>${sub ? `<div class="mute">${sub}</div>` : ''}</div><div class="acts">${acts || ''}</div></div>${body}`;
const opts = o => Object.entries(o).map(([k, v]) => [k, L(v)]);

/* Sortable table with text search. cols: [label, cell(row), sortValue(row), numeric] */
function grid(host, rows, cols, { link, text } = {}) {
  let sort = null, dir = 1;
  const draw = () => {
    const needle = (host.dataset.q || '').trim().toLowerCase();
    let r = rows.filter(x => (!host.filter || host.filter(x)) && (!needle || text(x).toLowerCase().includes(needle)));
    if (sort != null) r = [...r].sort((a, b) => { const [x, y] = [cols[sort][2](a), cols[sort][2](b)]; return (x == null) - (y == null) || (typeof x === 'number' ? x - y : String(x).localeCompare(String(y), LANG)) * dir; });
    host.innerHTML = r.length ? `<div class="scroll"><table><thead><tr>${cols.map((c, i) => `<th class="${c[3] ? 'n' : ''}" ${sort === i ? `aria-sort="${dir > 0 ? 'ascending' : 'descending'}"` : ''}><button data-s="${i}">${esc(c[0])}${sort === i ? (dir > 0 ? ' ↑' : ' ↓') : ''}</button></th>`).join('')}</tr></thead><tbody>${r.map(x => `<tr ${link ? `class="go" data-href="${link(x)}"` : ''}>${cols.map(c => `<td class="${c[3] ? 'n' : ''}">${c[1](x)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : `<div class="empty">${rows.length ? t('noMatch') : t('noRows')}</div>`;
  };
  host.onclick = e => { const s = e.target.closest('[data-s]'), g = e.target.closest('[data-href]'); if (s) { dir = sort === +s.dataset.s ? -dir : 1; sort = +s.dataset.s; draw(); } else if (g && !e.target.closest('a,button')) go(g.dataset.href); };
  host.redraw = draw; draw();
}

/* ---- dashboard ---- */
let charts = [];
function chart(id, type, data, options, rows, heads) {
  const cv = $('#' + id); if (!cv) return;
  Chart.defaults.font.family = 'Plex'; Chart.defaults.color = '#5a6574'; Chart.defaults.locale = 'en-US';
  charts.push(new Chart(cv, { type, data, options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false }, tooltip: { rtl: isAr(), textDirection: isAr() ? 'rtl' : 'ltr' }, ...(options.plugins || {}) }, ...options } }));
  $('#' + id + 'T').innerHTML = `<table><thead><tr>${heads.map((h, i) => `<th class="${i ? 'n' : ''}">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td class="${i ? 'n' : ''}">${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}
const chartCard = (id, title, empty, sub) => `<div class="card"><h2>${esc(title)}</h2>${sub ? `<p class="small mute">${esc(sub)}</p>` : ''}${empty ? `<div class="empty">${t('noData')}</div>` : `<div class="chart"><canvas id="${id}" role="img" aria-label="${esc(title)}"></canvas></div><details class="small"><summary>${t('showTable')}</summary><div class="scroll" id="${id}T"></div></details>`}</div>`;
function bars(id, labels, values, { horizontal, valueLabel, fmt = num, onPick, head } = {}) {
  const val = horizontal ? 'x' : 'y', lab = horizontal ? 'y' : 'x';
  chart(id, 'bar', { labels, datasets: [{ data: values, backgroundColor: '#2f6296', hoverBackgroundColor: '#1c3454', borderRadius: 4, maxBarThickness: 26 }] }, {
    indexAxis: horizontal ? 'y' : 'x', onClick: (_, e) => e[0] && onPick?.(e[0].index),
    scales: { [val]: { beginAtZero: true, reverse: horizontal && isAr(), title: { display: true, text: valueLabel }, ticks: { precision: 0, maxTicksLimit: 7, maxRotation: 0 }, grid: { color: '#e9ebef' }, border: { display: false } },
      [lab]: { grid: { display: false }, position: horizontal && isAr() ? 'right' : undefined, reverse: !horizontal && isAr() } },
    plugins: { legend: { display: false }, tooltip: { rtl: isAr(), textDirection: isAr() ? 'rtl' : 'ltr', callbacks: { label: c => `${valueLabel}: ${fmt(c.raw)}` } } },
  }, labels.map((l, i) => [l, fmt(values[i])]), [head, valueLabel]);
}
async function dashboardView(host) {
  const d = await api('GET', '/api/dashboard'), k = d.kpis, has = x => k[x] !== undefined;
  const row = (label, v, href) => `<div><dt>${href ? `<a href="${href}">${label}</a>` : label}</dt><dd>${v}</dd></div>`;
  const sar = v => v == null ? '—' : `${money(v)} <span class="small mute">${t('sar')}</span>`;
  const top = d.revenue?.slice(0, 12);
  const gaps = can('manage_pricing') && !k.quotes_issued ? configGaps(await api('GET', '/api/config')) : {}, tabName = { general: 'cfgGeneral', services: 'cfgServices', tiers: 'cfgTiers', complexity: 'cfgComplexity' };
  const todo = Object.entries(gaps).filter(([, x]) => x.length).map(([k, x]) => `<li><a href="#/config/${k}">${t(tabName[k])}</a> (${x.length})</li>`);
  if (can('manage_users') && !k.quotes_issued && META.staff.length < 2) todo.push(`<li><a href="#/users">${t('setupUser')}</a></li>`);
  host.innerHTML = page(t('dashboard'), '', `<button id="xl">${t('exportClients')}</button><button id="pr">${t('print')}</button>${can('edit_client') ? `<button class="pri" id="new">${t('newClient')}</button>` : ''}`, `${todo.length ? `<div class="note warn"><strong>${t('setupTitle')}</strong><p style="margin:6px 0">${t('setupText')}</p><ul>${todo.join('')}</ul></div>` : ''}
  <div class="kpis"><div class="card hero" style="margin:0"><h2>${has('mrr') ? t('mrr') : t('activeClients')}</h2><div class="big">${has('mrr') ? `${money(k.mrr)} <small>${t('sar')}</small>` : num(k.active)}</div>${has('mrr') ? `<p class="small mute">${t('mrrNote')}</p>` : ''}<dl>${has('mrr') ? row(t('activeClients'), num(k.active)) + row(t('avgFee'), money(k.avg_fee)) : ''}${has('hours') ? row(t('workload'), `${num(k.hours)}`) : ''}</dl>${k.hours_unknown ? `<p class="small mute" style="margin:8px 0 0">${t('hoursUnknown')}: ${k.hours_unknown}</p>` : ''}</div>
  <div class="card" style="margin:0"><h2>${t('pipeline')}</h2><dl>${row(t('totalClients'), num(k.clients), '#/clients')}${row(t('prospects'), num(k.prospects), '#/clients?status=lead')}${row(t('pendingKyc'), num(k.pending_kyc))}${row(t('assessed'), num(k.assessed))}</dl></div>
  <div class="card" style="margin:0"><h2>${t('quotes')}</h2>${has('quotes_issued') ? `<dl>${row(t('quotesIssued'), num(k.quotes_issued), '#/quotes')}${row(t('quotesPending'), num(k.quotes_pending), '#/quotes?status=pending_approval')}${row(t('notQuoted'), num(d.unquoted.length))}</dl>` : `<p class="mute">${t('noAccess')}</p>`}</div></div>
  <div class="card"><h2>${t('stages')}</h2><div class="pipe">${d.status.map(s => `<a class="${s.n ? '' : 'zero'}" href="#/clients?status=${s.status}"><b class="num">${s.n}</b>${esc(L(s))}</a>`).join('')}</div></div>
  <div class="cols">${chartCard('cA', t('byActivity'), !d.by_activity.length)}${chartCard('cV', t('byVolume'), !d.by_volume.some(x => x.n), d.volume_unknown ? `${t('volumeUnknown')}: ${d.volume_unknown}` : '')}
  ${chartCard('cL', t('byLevel'), !d.by_level.some(x => x.n))}${d.revenue ? chartCard('cR', t('byRevenue'), !d.revenue.length) : ''}${d.fee_hours ? chartCard('cH', t('feeHours'), !d.fee_hours.length, t('feeHoursNote')) : ''}
  ${d.unquoted ? `<div class="card"><h2>${t('notQuoted')}</h2>${d.unquoted.length ? `<div class="scroll" style="max-height:310px"><table><thead><tr><th>${t('client')}</th><th>${t('status')}</th></tr></thead><tbody>${d.unquoted.map(c => `<tr class="go" data-href="#/client/${c.id}"><td><a href="#/client/${c.id}">${esc(c.name)}</a></td><td>${statusTag(c.status)}</td></tr>`).join('')}</tbody></table></div>` : `<div class="empty">${t('allQuoted')}</div>`}</div>` : ''}</div>`);
  const n = t('clientsCount');
  if (d.by_activity.length) bars('cA', d.by_activity.map(L), d.by_activity.map(x => x.n), { horizontal: true, valueLabel: n, head: t('activity') });
  bars('cV', d.by_volume.map(x => isolate(L(x))), d.by_volume.map(x => x.n), { valueLabel: n, head: t('monthlyTx') });
  bars('cL', d.by_level.map(x => L(x).split(' – ')[0]), d.by_level.map(x => x.n), { valueLabel: n, head: t('complexity') });
  if (top?.length) bars('cR', top.map(x => x.name), top.map(x => +x.fee), { horizontal: true, valueLabel: t('monthlyFeeSar'), fmt: money, head: t('client'), onPick: i => go(`#/client/${top[i].id}`) });
  if (d.fee_hours?.length) chart('cH', 'scatter', { datasets: [{ data: d.fee_hours.map(p => ({ x: +p.hours, y: +p.fee })), backgroundColor: '#2f6296', borderColor: '#fff', borderWidth: 2, pointRadius: 7, pointHoverRadius: 9 }] }, {
    onClick: (_, e) => e[0] && go(`#/client/${d.fee_hours[e[0].index].id}`),
    scales: { x: { beginAtZero: true, title: { display: true, text: t('monthlyHours') }, grid: { color: '#e9ebef' } }, y: { beginAtZero: true, title: { display: true, text: t('monthlyFeeSar') }, grid: { color: '#e9ebef' } } },
    plugins: { legend: { display: false }, tooltip: { rtl: isAr(), textDirection: isAr() ? 'rtl' : 'ltr', callbacks: { label: c => { const p = d.fee_hours[c.dataIndex]; return [p.name, `${t('monthlyHours')}: ${num(p.hours)}`, `${t('monthlyFeeSar')}: ${money(p.fee)}`, ...(+p.hours ? [`${t('feePerHour')}: ${money(p.fee / p.hours)}`] : [])]; } } } },
  }, d.fee_hours.map(p => [p.name, num(p.hours), money(p.fee), +p.hours ? money(p.fee / p.hours) : '—']), [t('client'), t('monthlyHours'), t('monthlyFeeSar'), t('feePerHour')]);
  $('#xl').onclick = e => act(e.target, () => download(`/api/reports/clients.xlsx?lang=${LANG}`));
  $('#pr').onclick = () => print();
  if ($('#new')) $('#new').onclick = () => go('#/clients/new');
  host.onclick = e => { const g = e.target.closest('tr[data-href]'); if (g && !e.target.closest('a')) go(g.dataset.href); };
}

/* ---- clients ---- */
async function clientsView(host, arg, qs) {
  if (arg === 'new') return clientForm(host, null);
  const rows = await api('GET', '/api/clients'), first = rows[0] || {};
  const acts = [...new Set(rows.map(r => r['activity_' + LANG]).filter(Boolean))].sort();
  host.innerHTML = page(t('clients'), '', `<button id="xl">${t('exportExcel')}</button>${can('edit_client') ? `<button class="pri" id="new">${t('newClient')}</button>` : ''}`,
    `<div class="card"><div class="filters"><input type="search" id="s" placeholder="${t('searchClients')}" aria-label="${t('searchClients')}">
    <select id="fs" aria-label="${t('status')}"><option value="">${t('allStatuses')}</option>${opts(META.statuses).map(([k, v]) => `<option value="${k}" ${qs.get('status') === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>
    <select id="fa" aria-label="${t('activity')}"><option value="">${t('allActivities')}</option>${acts.map(a => `<option>${esc(a)}</option>`).join('')}</select>
    ${'level' in first ? `<select id="fl" aria-label="${t('complexity')}"><option value="">${t('allLevels')}</option>${opts(META.levels).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>` : ''}</div><div id="g"></div></div>`);
  const g = $('#g');
  g.filter = r => (!$('#fs').value || r.status === $('#fs').value) && (!$('#fa').value || r['activity_' + LANG] === $('#fa').value) && (!$('#fl')?.value || r.level === $('#fl').value);
  grid(g, rows, [[t('client'), r => `<a href="#/client/${r.id}">${esc(r.name)}</a><div class="small mute">${ltr(r.cr_number)}</div>`, r => r.name], [t('activity'), r => esc(r['activity_' + LANG] || '—'), r => r['activity_' + LANG]],
    [t('status'), r => statusTag(r.status), r => Object.keys(META.statuses).indexOf(r.status)], [t('assigned'), r => esc(r.assigned || '—'), r => r.assigned],
    ...('level' in first ? [[t('complexity'), r => esc(r.level ? L(META.levels[r.level]).split(' – ')[0] : '—'), r => r.level ? Object.keys(META.levels).indexOf(r.level) : null], [t('completeness'), r => r.completeness == null ? '—' : r.completeness + '%', r => r.completeness, 1]] : []),
    ...('agreed_monthly_fee' in first ? [[t('agreedFee'), r => money(r.agreed_monthly_fee), r => r.agreed_monthly_fee == null ? null : +r.agreed_monthly_fee, 1]] : [])],
    { link: r => `#/client/${r.id}`, text: r => `${r.name} ${r.cr_number || ''} ${r.contact || ''} ${r.mobile || ''}` });
  $('#s').oninput = e => { g.dataset.q = e.target.value; g.redraw(); };
  $$('.filters select').forEach(s => { s.onchange = g.redraw; });
  $('#xl').onclick = e => act(e.target, () => download(`/api/reports/clients.xlsx?lang=${LANG}`));
  if ($('#new')) $('#new').onclick = () => go('#/clients/new');
}
function clientForm(host, d) {
  const c = d?.client || {}, k = d?.contact || {};
  const f = [['name', t('companyName'), { required: 1 }], ['cr_number', t('cr'), { attrs: 'inputmode="numeric" pattern="\\d{10}" dir="ltr"', hint: t('crHint') }], ['vat_number', t('vatNumber'), { attrs: 'inputmode="numeric" pattern="3\\d{13}3" dir="ltr"', hint: t('vatHint') }],
    ['incorporation_date', t('incorporated'), { type: 'date' }], ['legal_type', t('legalType'), { options: opts(META.legal_types) }],
    ['activity_id', t('activity'), { options: META.activities.filter(a => a.active || a.id === c.activity_id).map(a => [a.id, L(a)]) }], ['activity_detail', t('activityDetail'), {}],
    ['fiscal_year_end', t('fye'), { attrs: 'placeholder="12-31" pattern="\\d{2}-\\d{2}" dir="ltr"', hint: t('fyeHint') }], ['branches', t('branches'), { type: 'number', attrs: 'min="1"', hint: t('branchesHint') }], ['locations', t('locations'), { type: 'number', attrs: 'min="0"' }],
    ['annual_revenue', t('revenue'), { attrs: 'inputmode="decimal" dir="ltr"', hint: t('revenueHint') }], ['website', t('website'), { attrs: 'dir="ltr"' }], ['address', t('address'), { wide: 1 }],
    ['assigned_to', t('assigned'), { options: META.staff.map(s => [s.id, `${person(s.full_name)} – ${t('r_' + s.role)}`]) }]];
  host.innerHTML = page(d ? t('editClient') : t('newClient'), d ? esc(c.name) : '', '', `<form><div class="card"><h2>${t('companyInfo')}</h2><div class="grid">${f.map(([name, label, o]) => field({ name, label, value: c[name], ...o })).join('')}</div></div>
    <div class="card"><h2>${t('contactPerson')}</h2><div class="grid">${[['c_name', t('personName'), k.name], ['c_position', t('position'), k.position], ['c_email', t('email'), k.email, 'dir="ltr"', 'email'], ['c_mobile', t('mobile'), k.mobile, 'dir="ltr"', 'tel']].map(([name, label, value, attrs, type]) => field({ name, label, value, attrs, type })).join('')}</div></div>
    <div class="acts"><button class="pri">${t('save')}</button><button type="button" id="x">${t('cancel')}</button></div></form>`);
  $('#x').onclick = () => d ? render() : go('#/clients');
  $('form', host).onsubmit = async e => {
    e.preventDefault(); const v = formData(e.target), b = { contact: {} };
    for (const [n, x] of Object.entries(v)) { if (n.startsWith('c_')) b.contact[n.slice(2)] = x || null; else b[n] = x === '' ? null : ['activity_id', 'branches', 'locations', 'assigned_to'].includes(n) ? Number(x) : x; }
    let id = c.id;
    if (await act($('.pri', e.target), async () => { if (d) await api('PUT', `/api/clients/${id}`, b); else id = (await api('POST', '/api/clients', b)).id; }, t('saved'))) d ? render() : go(`#/client/${id}/kyc`);
  };
}

async function clientView(host, id, tab = 'overview') {
  const d = await api('GET', `/api/clients/${id}`), c = d.client, seeA = ['assess', 'review_assessment', 'view_pricing'].some(p => can(p));
  const tabs = [['overview', t('overview')], ['kyc', t('questionnaire')], ['documents', t('documents')], ...(seeA ? [['assessment', t('assessment')]] : []), ...(can('view_pricing') ? [['pricing', t('pricing')]] : []), ...(can('view_quotes') ? [['quotes', t('quotesContracts')]] : []), ['activity', t('notesComms')], ...(can('view_audit') ? [['audit', t('audit')]] : [])];
  const moves = can('edit_client') ? META.moves[c.status] : [];
  host.innerHTML = page(c.name, `${statusTag(c.status)} ${c.cr_number ? ltr(c.cr_number) : ''}`, `${moves.length ? `<select id="mv" style="width:auto" aria-label="${t('changeStatus')}"><option value="">${t('changeStatus')}</option>${moves.map(m => `<option value="${m}">${m === 'resume' ? t('resume') : esc(L(META.statuses[m]))}</option>`).join('')}</select>` : ''}`,
    `<nav class="tabs">${tabs.map(([k, v]) => `<a href="#/client/${id}/${k}" class="${k === tab ? 'on' : ''}" ${k === tab ? 'aria-current="page"' : ''}>${esc(v)}</a>`).join('')}</nav><div id="tab"></div>`);
  if ($('#mv')) $('#mv').onchange = e => { const s = e.target.value; e.target.value = ''; ask(`${t('changeStatus')}: ${s === 'resume' ? t('resume') : L(META.statuses[s])}`, [{ name: 'note', label: t('noteReason'), type: 'textarea', required: s === 'closed' }], async v => { await api('POST', `/api/clients/${id}/status`, { status: s, note: v.note || null }); render(); }, t('confirm'), s === 'closed' ? t('closeWarn') : ''); };
  $('.tabs a.on')?.scrollIntoView({ block: 'nearest', inline: 'center' });
  await ({ overview: ovTab, kyc: kycTab, documents: docTab, assessment: asTab, pricing: prTab, quotes: quTab, activity: acTab, audit: (h, x) => auditTable(h, x.client.id) }[tab] || ovTab)($('#tab'), d);
}
function ovTab(h, d) {
  const c = d.client, a = META.activities.find(x => x.id === c.activity_id), k = d.contact;
  const kv = xs => `<dl class="kv">${xs.map(([l, v]) => `<div><dt>${esc(l)}</dt><dd>${v || '—'}</dd></div>`).join('')}</dl>`;
  h.innerHTML = `<div class="card"><div class="head" style="margin-bottom:14px"><h2 style="margin:0">${t('companyInfo')}</h2><div class="acts">${can('edit_client') ? `<button id="ed">${t('edit')}</button>` : ''}${can('delete_client') ? `<button class="danger" id="del">${t('delete')}</button>` : ''}</div></div>
  ${kv([[t('legalType'), esc(L(META.legal_types[c.legal_type]))], [t('activity'), esc(a ? L(a) : '') + (c.activity_detail ? ` – ${esc(c.activity_detail)}` : '')], [t('vatNumber'), c.vat_number && ltr(c.vat_number)], [t('incorporated'), c.incorporation_date && ltr(c.incorporation_date)], [t('fye'), c.fiscal_year_end && ltr(c.fiscal_year_end)], [t('branches'), c.branches], [t('locations'), c.locations], [t('revenue'), c.annual_revenue && money(c.annual_revenue)], [t('website'), c.website && ltr(c.website)], [t('address'), esc(c.address || '')], [t('assigned'), esc(META.staff.find(s => s.id === c.assigned_to)?.full_name || '')]])}</div>
  <div class="cols"><div class="card"><h2>${t('contacts')}</h2>${[k, ...d.contacts].filter(Boolean).map(x => `<p><strong>${esc(x.name)}</strong> ${esc(x.position || '')}<br>${[x.mobile, x.email].filter(Boolean).map(ltr).join(' · ')} ${!x.is_primary && can('edit_client') ? `<button class="link" data-dk="${x.id}">${t('remove')}</button>` : ''}</p>`).join('') || `<p class="mute">${t('noRows')}</p>`}${can('edit_client') ? `<button id="ak">${t('addContact')}</button>` : ''}</div>
  <div class="card"><h2>${t('statusHistory')}</h2><ul class="time">${d.history.map(x => `<li><strong>${esc(L(META.statuses[x.new_status]))}</strong><div class="small mute">${esc(x.user)} · ${when(x.ts)}</div>${x.note ? `<div>${esc(x.note)}</div>` : ''}</li>`).join('')}</ul></div></div>`;
  if ($('#ed')) $('#ed').onclick = () => clientForm($('main'), d);
  if ($('#del')) $('#del').onclick = () => ask(t('deleteClient'), [], async () => { await api('DELETE', `/api/clients/${c.id}`); go('#/clients'); }, t('delete'), t('deleteWarn'));
  if ($('#ak')) $('#ak').onclick = () => ask(t('addContact'), [{ name: 'name', label: t('personName'), required: 1 }, { name: 'position', label: t('position') }, { name: 'email', label: t('email'), type: 'email' }, { name: 'mobile', label: t('mobile') }], async v => { await api('POST', `/api/clients/${c.id}/contacts`, v); render(); });
  $$('[data-dk]', h).forEach(b => { b.onclick = () => act(b, async () => { await api('DELETE', `/api/clients/${c.id}/contacts/${b.dataset.dk}`); render(); }); });
}

async function kycTab(h, d) {
  const id = d.client.id, k = await api('GET', `/api/clients/${id}/kyc`), edit = can('edit_kyc') && d.client.status !== 'closed', sv = k.services;
  const active = l => l && !l.submitted_at && new Date(l.expires_at) > new Date();
  const crit = k.missing.filter(m => m.critical);
  h.innerHTML = `<div class="card"><div class="head" style="margin:0"><div style="flex:1 1 260px"><strong>${t('completeness')}: ${pct(k.completeness)}</strong><div class="meter"><i style="width:${k.completeness}%"></i></div><span class="small mute">${t('essentialMissing')}: ${crit.length}</span></div>
   ${can('send_questionnaire') && d.client.status !== 'closed' ? `<div><div class="acts"><button id="lk">${t('makeLink')}</button>${active(d.link) ? `<button id="rv">${t('revokeLink')}</button>` : ''}</div><div class="small mute" style="margin-top:6px">${d.link ? (d.link.submitted_at ? `${t('linkSubmitted')}: ${when(d.link.submitted_at)}` : `${t('linkValid')}: ${when(d.link.expires_at)}`) : ''}</div></div>` : ''}</div></div>
   ${k.alerts.length ? note(k.alerts[0].severity === 'critical' ? 'bad' : 'warn', t('alerts'), k.alerts) : ''}<div id="qh"></div>`;
  const svcHtml = () => `<p class="small mute">${t('servicesHint')}</p><div class="scroll"><table class="svc"><thead><tr><th>${t('required')}</th><th>${t('service')}</th><th>${t('frequency')}</th><th>${t('responsibility')}</th><th>${t('extraWork')}</th></tr></thead><tbody>${META.services.map(s => { const v = sv[s.code] || {}, on = v.required, fr = s.category === 'one_time' ? ['one_time'] : ['monthly', 'quarterly', 'annual'];
    return `<tr data-sv="${s.code}"><td><input type="checkbox" data-f="required" ${on ? 'checked' : ''} aria-label="${esc(L(s))}"></td><td>${esc(L(s))}${s.category === 'compliance' ? `<div class="small mute">${t('separateFee')}</div>` : ''}</td><td><select data-f="frequency" ${on ? '' : 'disabled'} aria-label="${t('frequency')}">${fr.map(f => `<option value="${f}" ${(v.frequency || s.default_frequency) === f ? 'selected' : ''}>${esc(L(META.frequencies[f]))}</option>`).join('')}</select></td><td><select data-f="responsibility" ${on ? '' : 'disabled'} aria-label="${t('responsibility')}">${opts(META.responsibility).map(([r, x]) => `<option value="${r}" ${(v.responsibility || 'full') === r ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select></td><td><input data-f="extra_work" maxlength="1000" placeholder="${t('extraWork')}" value="${esc(v.extra_work || '')}" ${on ? '' : 'disabled'} aria-label="${t('extraWork')}"></td></tr>`; }).join('')}</tbody></table></div>`;
  const need = new Set();
  const calc = () => { need.clear(); Object.entries(sv).forEach(([c, v]) => v.required && need.add(c)); };
  calc();
  const qn = questionnaire($('#qh'), {
    questions: META.questions, sections: META.sections, answers: k.answers, banks: k.banks, scope: q => q.critical_for.some(x => need.has(x)),
    save: p => api('PUT', `/api/clients/${id}/kyc`, p),
    extra: [{ id: 'services', label: t('servicesScope'), html: svcHtml, bind: (sec, draw) => sec.addEventListener('change', e => { const tr = e.target.closest('[data-sv]'); if (!tr) return; const g = n => $(`[data-f=${n}]`, tr);
      const v = { required: g('required').checked, frequency: g('frequency').value, responsibility: g('responsibility').value, extra_work: g('extra_work').value || null };
      act(null, async () => { await api('PUT', `/api/clients/${id}/services`, { [tr.dataset.sv]: v }); sv[tr.dataset.sv] = v; calc(); $$('select,input[data-f=extra_work]', tr).forEach(x => { x.disabled = !v.required; }); const s = $('#saveState'); if (s) s.textContent = t('saved'); }); }) }],
    done: edit ? { label: t('completeKyc'), run: async () => { await api('POST', `/api/clients/${id}/kyc/complete`); if (can('assess')) await api('POST', `/api/clients/${id}/assessments`); toast(t('kycDone')); go(`#/client/${id}/${can('assess') ? 'assessment' : 'overview'}`); } } : null,
  });
  window.leaveForm = qn.flush;
  if (!edit) { const lock = () => $$('#qh section input,#qh section select,#qh .yn button,#qh [data-addbank],#qh [data-delbank]').forEach(x => { x.disabled = true; }); lock(); new MutationObserver(lock).observe($('#qh'), { childList: true }); }
  if ($('#lk')) $('#lk').onclick = e => act(e.target, async () => { const r = await api('POST', `/api/clients/${id}/link`), url = `${location.origin}/q#${r.token}`;
    const x = dialog(`<h2>${t('linkReady')}</h2><p>${t('linkText')}</p><input readonly dir="ltr" value="${esc(url)}" aria-label="URL"><div class="acts"><button class="pri">${t('copy')}</button><button data-x>${t('close')}</button></div>`);
    $('.pri', x).onclick = async () => { $('input', x).select(); try { await navigator.clipboard.writeText(url); } catch { document.execCommand('copy'); } toast(t('copied')); }; $('[data-x]', x).onclick = () => x.close(); x.addEventListener('close', render); });
  if ($('#rv')) $('#rv').onclick = e => act(e.target, async () => { await api('DELETE', `/api/clients/${id}/link`); render(); }, t('revoked'));
}

async function docTab(h, d) {
  const id = d.client.id, x = await api('GET', `/api/clients/${id}/documents`), up = can('upload_documents');
  const miss = x.checklist.filter(c => c.state === 'missing');
  const st = c => c.state === 'uploaded' ? `<span class="tag ok">${t('received')}</span>` : c.state === 'waived' ? `<span class="tag warn">${t('waived')}</span>` : `<span class="tag ${c.required ? 'bad' : ''}">${t('missing')}</span>`;
  h.innerHTML = `${miss.some(m => m.required) ? note('bad', t('docsBlock'), miss.filter(m => m.required)) : ''}<div class="cols"><div class="card"><h2>${t('checklist')}</h2><div class="scroll"><table><tbody>${x.checklist.map(c => `<tr><td>${esc(L(c))}<div class="small mute">${c.required ? t('requiredDoc') : t('usefulDoc')}</div></td><td>${st(c)}</td><td>${up && c.state !== 'uploaded' ? `<button class="link" data-up="${c.type}">${t('upload')}</button>` : ''}${can('waive_documents') && c.required && c.state === 'missing' ? `<button class="link" data-wv="${c.type}">${t('waive')}</button>` : ''}</td></tr>`).join('')}</tbody></table></div></div>
  <div class="card"><h2>${t('files')}</h2>${up ? `<div class="acts" style="margin-bottom:12px"><select id="dt" style="width:auto;max-width:100%" aria-label="${t('docType')}">${opts(META.doc_types).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select><button id="ub">${t('upload')}</button></div>` : ''}<p class="small mute">${t('fileTypes')}</p>
  ${x.files.length ? `<div class="scroll"><table><tbody>${x.files.map(f => `<tr><td>${esc(L(META.doc_types[f.doc_type]))}<div class="small mute">${f.original_name ? ltr(f.original_name) : `${t('waived')}: ${esc(f.waived_reason)}`}<br>${esc(f.uploaded_by)} · ${when(f.uploaded_at)}</div></td><td>${f.original_name ? `<button class="link" data-dl="${f.id}">${t('open')}</button>` : ''}${up ? `<button class="link" data-rm="${f.id}">${t('delete')}</button>` : ''}</td></tr>`).join('')}</tbody></table></div>` : `<div class="empty">${t('noRows')}</div>`}</div></div><input type="file" id="fi" hidden accept=".pdf,.xlsx,.xls,.csv,.docx,.png,.jpg,.jpeg">`;
  let type; const pick = k => { type = k; $('#fi').value = ''; $('#fi').click(); };
  $('#fi').onchange = e => act(null, async () => { const f = new FormData(); f.append('doc_type', type); f.append('file', e.target.files[0]); await api('POST', `/api/clients/${id}/documents`, f); render(); }, t('uploaded'));
  if ($('#ub')) $('#ub').onclick = () => pick($('#dt').value);
  $$('[data-up]', h).forEach(b => { b.onclick = () => pick(b.dataset.up); });
  $$('[data-wv]', h).forEach(b => { b.onclick = () => ask(`${t('waive')}: ${L(META.doc_types[b.dataset.wv])}`, [{ name: 'reason', label: t('reason'), type: 'textarea', required: 1, attrs: 'minlength="3"' }], async v => { const f = new FormData(); f.append('doc_type', b.dataset.wv); f.append('reason', v.reason); await api('POST', `/api/clients/${id}/documents/waive`, f); render(); }); });
  $$('[data-dl]', h).forEach(b => { b.onclick = () => act(b, () => download(`/api/documents/${b.dataset.dl}/file`)); });
  $$('[data-rm]', h).forEach(b => { b.onclick = () => ask(t('deleteFile'), [], async () => { await api('DELETE', `/api/documents/${b.dataset.rm}`); render(); }, t('delete')); });
}

async function asTab(h, d) {
  const id = d.client.id, r = await api('GET', `/api/clients/${id}/assessments`), a = r.current, open = d.client.status !== 'closed';
  const run = can('assess') && open ? `<button id="run" class="${a && !a.stale ? '' : 'pri'}">${a ? t('rerun') : t('run')}</button>` : '';
  if (!a) { h.innerHTML = `<div class="card empty"><p>${t('noAssessment')}</p>${run}</div>`; bindRun(); return; }
  const x = a.result, H = x.hours, rev = can('review_assessment') && open && a.status !== 'reviewed';
  const st = { preliminary: ['', t('as_preliminary')], completed: ['warn', t('as_completed')], reviewed: ['ok', t('as_reviewed')] }[a.status];
  h.innerHTML = `${a.stale ? note('warn', t('stale')) : ''}${a.review_note && a.status === 'preliminary' ? note('warn', `${t('returned')}: ${a.review_note}`) : ''}
  <div class="card"><div class="head"><div><h2 style="margin:0">${esc(L(META.levels[a.level]))} <span class="tag ${st[0]}">${st[1]}</span></h2><span class="mute">${t('version')} ${a.version} · ${t('points')}: ${a.score}${r.current.rules_approved ? '' : ` · ${t('rulesUnapproved')}`}</span></div><div class="acts">${run}<button id="pdf">PDF</button>${a.status === 'preliminary' && can('assess') && open ? `<button class="pri" id="cmp">${t('finalise')}</button>` : ''}${a.status === 'completed' && rev ? `<button id="ret">${t('return')}</button><button class="pri" id="rvw">${t('approveAssessment')}</button>` : ''}</div></div>
  <div class="grid"><div><strong>${t('completeness')}: ${pct(a.completeness)}</strong><div class="meter"><i style="width:${a.completeness}%"></i></div></div><div><strong>${t('confidence')}: ${pct(a.confidence)}</strong><div class="meter"><i style="width:${a.confidence}%"></i></div><div class="small mute">${x.confidence_parts.map(p => `${esc(L(p))}: ${pct(p.pct)} (${t('weight')} ${p.weight}%)`).join('<br>')}</div></div>
  <div><strong>${t('monthlyHours')}: ${num(H.monthly)}${H.complete ? '' : ` (${t('incomplete')})`}</strong><div class="small mute">${t('oneTimeHours')}: ${num(H.one_time)}</div></div></div></div>
  ${a.blockers.length && a.status === 'preliminary' ? note('bad', t('notReady'), a.blockers) : ''}${x.alerts.length ? note('warn', t('alerts'), x.alerts) : ''}
  <div class="card"><h2>${t('volumes')}</h2><div class="scroll"><table><thead><tr><th>${t('operation')}</th><th class="n">${t('volume')}</th><th>${t('basis')}</th>${rev ? '<th></th>' : ''}</tr></thead><tbody>${Object.entries(x.volumes).filter(([k]) => x.scope[k]).map(([k, v]) => `<tr><td>${esc(L(META.drivers[k]))}</td><td class="n">${v.volume == null ? `<span class="tag bad">${t('notStated')}</span>` : num(v.volume)}</td><td class="small">${esc(v['note_' + LANG])}${v.override_reason ? `<div><span class="tag warn">${t('adjusted')}</span> ${t('was')} ${num(v.questionnaire_volume)} – ${esc(v.override_reason)}</div>` : ''}</td>${rev ? `<td><button class="link" data-ov="${k}">${t('adjust')}</button></td>` : ''}</tr>`).join('')}</tbody></table></div></div>
  <div class="cols"><div class="card"><div class="head" style="margin-bottom:8px"><h2 style="margin:0">${t('hoursTitle')}</h2>${rev ? `<button id="ah">${t('adjustHours')}</button>` : ''}</div>${H.complete ? '' : note('warn', t('standardsMissing'), H.missing)}<div class="scroll"><table><thead><tr><th>${t('work')}</th><th class="n">${t('volume')}</th><th class="n">${t('standard')}</th><th class="n">${t('hours')}</th></tr></thead><tbody>${H.rows.map(w => `<tr><td>${esc(L(w))}${w.monthly ? '' : ` <span class="small mute">${t('once')}</span>`}</td><td class="n">${w.kind === 'volume' ? num(w.volume) : esc(w.volume ? L(META.frequencies[w.volume]) : '')}</td><td class="n">${w.standard == null ? '—' : `${num(w.standard)} ${w.kind === 'volume' ? t('min') : t('hr')}`}</td><td class="n">${num(w.hours)}</td></tr>`).join('')}<tr class="sum"><td colspan="3">${t('monthlyHours')}</td><td class="n">${num(H.monthly)}</td></tr></tbody></table></div>${a.adjust_reason ? `<p class="small mute" style="margin-top:8px">${t('adjusted')}: ${esc(a.adjust_reason)}</p>` : ''}</div>
  <div class="card"><h2>${t('complexityPoints')}</h2><div class="scroll"><table><thead><tr><th>${t('factor')}</th><th class="n">${t('value')}</th><th class="n">${t('points')}</th></tr></thead><tbody>${x.complexity.rows.map(c => `<tr><td>${esc(L(c))}</td><td class="n">${c.flag ? (c.value === '1' ? t('yes') : t('no')) : num(c.value)}</td><td class="n">${c.points}</td></tr>`).join('')}<tr class="sum"><td colspan="2">${t('total')}</td><td class="n">${x.complexity.score}</td></tr></tbody></table></div>${x.complexity.unknown.length ? `<p class="small mute" style="margin-top:10px">${t('unknownFactors')}: ${x.complexity.unknown.map(u => esc(L(u))).join(isAr() ? '، ' : ', ')}</p>` : ''}</div></div>
  ${x.missing.length ? `<details class="card"><summary><strong>${t('missingInfo')} (${x.missing.length})</strong></summary>${list(x.missing)}</details>` : ''}
  <div class="card"><h2>${t('versions')}</h2><div class="scroll"><table><thead><tr><th>${t('version')}</th><th>${t('status')}</th><th>${t('complexity')}</th><th class="n">${t('monthlyHours')}</th><th>${t('by')}</th><th>${t('reviewedBy')}</th></tr></thead><tbody>${r.versions.map(v => `<tr><td>${v.version}</td><td>${t('as_' + v.status)}</td><td>${esc(L(META.levels[v.level]))}</td><td class="n">${num(v.hours)}</td><td>${esc(v.created_by)}<div class="small mute">${when(v.created_at)}</div></td><td>${esc(v.reviewed_by || '—')}</td></tr>`).join('')}</tbody></table></div></div>`;
  bindRun();
  $('#pdf').onclick = e => act(e.target, () => download(`/api/assessments/${a.id}/pdf?lang=${LANG}`));
  if ($('#cmp')) $('#cmp').onclick = e => act(e.target, async () => { await api('POST', `/api/assessments/${a.id}/complete`); render(); }, t('finalised'));
  const review = (ok, title) => ask(title, [{ name: 'note', label: t('reviewNote'), type: 'textarea', required: !ok || x.alerts.length > 0 }], async v => { await api('POST', `/api/assessments/${a.id}/review`, { approve: ok, note: v.note || null }); render(); }, t('confirm'), ok && x.alerts.length ? t('alertsNote') : '');
  if ($('#rvw')) { $('#rvw').onclick = () => review(true, t('approveAssessment')); $('#ret').onclick = () => review(false, t('return')); }
  $$('[data-ov]', h).forEach(b => { b.onclick = () => ask(`${t('adjust')}: ${L(META.drivers[b.dataset.ov])}`, [{ name: 'volume', label: t('newVolume'), attrs: 'inputmode="decimal"' }, { name: 'reason', label: t('reason'), type: 'textarea' }], async v => { await api('PUT', `/api/assessments/${a.id}/override`, { driver: b.dataset.ov, volume: v.volume || null, reason: v.reason }); render(); }, null, t('adjustText')); });
  if ($('#ah')) $('#ah').onclick = () => ask(t('adjustHours'), [{ name: 'hours', label: t('extraHours'), value: a.adjust_hours, attrs: 'inputmode="decimal"' }, { name: 'reason', label: t('reason'), type: 'textarea', value: a.adjust_reason }], async v => { await api('PUT', `/api/assessments/${a.id}/hours`, { hours: v.hours || null, reason: v.reason }); render(); });
  function bindRun() { if ($('#run')) $('#run').onclick = e => act(e.target, async () => { await api('POST', `/api/clients/${id}/assessments`); render(); }, t('assessed_ok')); }
}

/* Price lines grouped by section. onReview adds a review checkbox per line. */
function priceTable(lines, review) {
  let sec, out = '';
  for (const x of lines) {
    if (x.section !== sec) { sec = x.section; out += `<tr class="sec"><td colspan="${review ? 5 : 4}">${esc(L(META.price_sections[sec]))}</td></tr>`; }
    const svc = META.services.some(s => s.code === x.code);
    out += `<tr>${review ? `<td><input type="checkbox" data-it="${x.id}" ${x.reviewed_by ? 'checked' : ''} ${review === 'edit' ? '' : 'disabled'} aria-label="${t('reviewed')}: ${esc(L(x))}"></td>` : ''}<td>${esc(L(x))}<div class="small mute">${esc(x['explain_' + LANG] || '')}${x.reviewed_by ? ` · ${t('reviewedBy')} ${esc(x.reviewed_by)}` : ''}</div></td><td class="n">${num(x.volume)}</td><td class="n">${x.unit_rate == null ? `<span class="tag bad">${t('needsSetup')}</span>` : money(x.unit_rate)}${x.unit_size > 1 && !svc ? `<div class="small mute">${t('per')} ${num(x.unit_size)}</div>` : ''}</td><td class="n">${money(x.amount)}</td></tr>`;
  }
  return `<div class="scroll"><table><thead><tr>${review ? `<th>${t('reviewed')}</th>` : ''}<th>${t('service')}</th><th class="n">${t('monthlyVolume')}</th><th class="n">${t('unitRate')}</th><th class="n">${t('amountSar')}</th></tr></thead><tbody>${out}</tbody></table></div>`;
}
function totalsCard(T, p) {
  const row = (l, v, b) => `<tr class="${b ? 'sum' : ''}"><td>${l}</td><td class="n">${v}</td></tr>`;
  return `<div class="cols"><div class="card"><h2>${t('monthlyFees')}</h2><table><tbody>${row(t('subtotal'), money(T.subtotal))}${row(`${t('afterComplexity')} (× ${num(p.multiplier ?? 1)})`, money(T.after_multiplier))}${row(`${t('discount')} (${pct(p.discount_pct)})`, `(${money(T.discount)})`)}${T.minimum_applied ? row(t('minApplied'), money(T.monthly_fee)) : ''}${row(t('monthlyFee'), money(T.monthly_fee), 1)}${row(t('complianceFees'), money(T.compliance))}${row(`${t('vat')} (${pct(p.vat_rate)})`, money(T.monthly_vat))}${row(t('monthlyTotal'), money(T.monthly_total), 1)}</tbody></table></div>
  <div class="card"><h2>${t('oneTimeFees')}</h2><table><tbody>${Object.entries(META.buckets).map(([k, v]) => row(esc(L(v)), money(T['one_time_' + k]))).join('')}${row(t('vat'), money(T.one_time_vat))}${row(t('oneTimeTotal'), money(T.one_time_total), 1)}</tbody></table></div></div>`;
}
function marginCard(m) {
  if (!m) return '';
  if (m.missing.length) return `<div class="card"><h2>${t('profitability')}</h2>${note('warn', t('marginMissing'), m.missing)}</div>`;
  const kv = (l, v) => `<div><dt>${l}</dt><dd class="num">${v}</dd></div>`;
  return `<div class="card"><h2>${t('profitability')}</h2>${m.below_target ? note('warn', t('belowTarget')) : ''}<dl class="kv">${kv(t('monthlyHours'), num(m.hours))}${kv(t('internalCost'), money(m.cost))}${kv(t('targetMargin'), m.target_pct + '%')}${kv(t('actualMargin'), m.actual_pct == null ? '—' : m.actual_pct + '%')}${kv(t('recommendedFee'), money(m.recommended_fee))}${kv(t('oneTimeCost'), money(m.one_time_cost))}</dl><p class="small mute" style="margin:12px 0 0">${t('marginNote')}</p></div>`;
}
async function prTab(h, d, discount = '') {
  const id = d.client.id, r = await api('GET', `/api/clients/${id}/pricing${discount !== '' ? `?discount=${encodeURIComponent(discount)}` : ''}`), p = r.pricing;
  if (!p) { h.innerHTML = `<div class="card empty">${t('noAssessment')}</div>`; return; }
  const v = k => r.volumes[k]?.volume, T = p.totals, act_ = META.activities.find(a => a.id === d.client.activity_id);
  const kv = (l, x) => `<div><dt>${l}</dt><dd class="num">${x}</dd></div>`, vol = k => v(k) == null ? t('notStated') : num(v(k)), extra = k => v(k) == null ? t('notStated') : num(+v(k));
  h.innerHTML = `${p.missing.length ? note('bad', t('setupNeeded'), p.missing) : ''}${r.blockers.length ? note('warn', t('beforeQuote'), r.blockers) : ''}
  <div class="card"><div class="head"><div><h2 style="margin:0">${t('pricingTitle')}</h2><span class="mute">${esc(d.client.name)} · ${esc(act_ ? L(act_) : '—')} · ${esc(L(META.levels[p.level]))}</span></div><div class="acts"><label class="small">${t('discount')} % <input id="dc" style="width:90px" inputmode="decimal" value="${esc(discount !== '' ? discount : p.discount_pct)}"></label><button id="xl">Excel</button>${can('create_quote') && d.client.status !== 'closed' ? `<button class="pri" id="mk">${t('createQuote')}</button>` : ''}</div></div>
  <dl class="kv">${kv(t('salesTx'), vol('sales'))}${kv(t('purchTx'), vol('purchases'))}${kv(t('bankTx'), vol('bank'))}${kv(t('bankAccounts'), vol('bank_accounts'))}${kv(t('payrollEmp'), vol('payroll'))}${kv(t('skus'), vol('skus'))}${kv(t('assetsN'), vol('assets'))}${kv(t('extraBranches'), extra('branches'))}${kv(t('monthlyHours'), num(p.hours.monthly) + (p.hours.complete ? '' : ` (${t('incomplete')})`))}${kv(t('confidence'), r.confidence + '%')}</dl></div>
  <div class="card"><h2>${t('feeDetails')}</h2>${priceTable(p.lines)}</div>${T ? totalsCard(T, p) + marginCard(p.margin) : ''}`;
  $('#dc').onchange = e => act(null, () => prTab(h, d, e.target.value.trim()));
  $('#xl').onclick = e => act(e.target, () => download(`/api/clients/${id}/pricing.xlsx?lang=${LANG}${discount !== '' ? `&discount=${encodeURIComponent(discount)}` : ''}`));
  if ($('#mk')) $('#mk').onclick = () => ask(t('createQuote'), [{ name: 'language', label: t('quoteLang'), required: 1, value: LANG, options: [['ar', t('langAr')], ['en', t('langEn')], ['both', t('bothLangs')]] }, { name: 'contract_months', label: t('contractMonths'), type: 'number', attrs: 'min="1" max="60"', required: 1 }, { name: 'notes_ar', label: t('notesAr'), type: 'textarea' }, { name: 'notes_en', label: t('notesEn'), type: 'textarea' }],
    async x => { const q = await api('POST', `/api/clients/${id}/quotes`, { ...x, contract_months: +x.contract_months, notes_ar: x.notes_ar || null, notes_en: x.notes_en || null, discount_pct: discount !== '' ? discount : null }); go(`#/quote/${q.id}`); }, t('createQuote'));
}

const quoteCols = withClient => [[t('reference'), q => `<a href="#/quote/${q.id}">${ltr(q.reference)}</a>`, q => q.id], ...(withClient ? [[t('client'), q => esc(q.client), q => q.client]] : []), [t('status'), q => quoteTag(q.status), q => q.status], [t('date'), q => ltr(q.quote_date), q => q.quote_date], [t('validUntil'), q => ltr(q.valid_until), q => q.valid_until],
  [t('monthlyNet'), q => money(q.monthly_fee), q => +q.monthly_fee, 1], [t('oneTimeTotal'), q => money(q.one_time_total), q => +q.one_time_total, 1], [t('contractValue'), q => money(q.contract_total), q => +q.contract_total, 1]];
async function quTab(h, d) {
  const qs = await api('GET', `/api/quotes?client_id=${d.client.id}`);
  h.innerHTML = `<div class="card"><h2>${t('contracts')}</h2>${d.contracts.length ? `<div class="scroll"><table><thead><tr><th>${t('reference')}</th><th>${t('status')}</th><th>${t('signedOn')}</th><th>${t('startDate')}</th><th class="n">${t('contractMonths')}</th><th class="n">${t('agreedFee')}</th></tr></thead><tbody>${d.contracts.map(c => `<tr><td>${ltr(c.reference)}</td><td>${t('k_' + c.status)}</td><td>${ltr(c.signed_on)}</td><td>${ltr(c.start_date)}</td><td class="n">${c.months}</td><td class="n">${money(c.agreed_monthly_fee)}</td></tr>`).join('')}</tbody></table></div>` : `<p class="mute">${t('noContract')}</p>`}</div><div class="card"><h2>${t('pricingHistory')}</h2><div id="g"></div></div>`;
  grid($('#g'), qs, quoteCols(false), { link: q => `#/quote/${q.id}`, text: q => q.reference });
}
async function quotesView(host, _a, qs) {
  const rows = await api('GET', '/api/quotes');
  host.innerHTML = page(t('quotes'), '', `<button id="xl">${t('exportExcel')}</button>`, `<div class="card"><div class="filters"><input type="search" id="s" placeholder="${t('searchQuotes')}" aria-label="${t('searchQuotes')}"><select id="fs" aria-label="${t('status')}"><option value="">${t('allStatuses')}</option>${Object.keys(QS).map(k => `<option value="${k}" ${qs.get('status') === k ? 'selected' : ''}>${t('q_' + k)}</option>`).join('')}</select></div><div id="g"></div></div>`);
  const g = $('#g'); g.filter = q => !$('#fs').value || q.status === $('#fs').value;
  grid(g, rows, quoteCols(true), { link: q => `#/quote/${q.id}`, text: q => `${q.reference} ${q.client}` });
  $('#s').oninput = e => { g.dataset.q = e.target.value; g.redraw(); }; $('#fs').onchange = g.redraw;
  $('#xl').onclick = e => act(e.target, () => download(`/api/reports/quotes.xlsx?lang=${LANG}`));
}
async function quoteView(host, id) {
  const q = await api('GET', `/api/quotes/${id}`), edit = q.status === 'draft' && can('create_quote'), left = q.items.filter(i => !i.reviewed_by).length, own = [q.created_by, q.submitted_by].includes(ME.username);
  const b = [];
  if (edit) b.push(`<button id="all">${t('reviewAll')}</button><button class="pri" id="sub" ${left ? 'disabled' : ''}>${t('submitApproval')}</button>`);
  if (q.status === 'pending_approval' && can('approve_quote')) b.push(`<button id="rej" ${own ? 'disabled' : ''}>${t('return')}</button><button class="pri" id="app" ${own ? 'disabled' : ''}>${t('approve')}</button>`);
  if (q.status === 'approved' && can('track_quotes')) b.push(`<button class="pri" id="snd">${t('markSent')}</button>`);
  if (q.status === 'sent' && can('track_quotes')) b.push(`<button id="no">${t('markRejected')}</button><button class="pri" id="yes">${t('markAccepted')}</button>`);
  if (['draft', 'pending_approval', 'approved'].includes(q.status) && can('create_quote')) b.push(`<button class="danger" id="wd">${t('withdraw')}</button>`);
  host.innerHTML = page(q.reference, `<a href="#/client/${q.client_id}/quotes">${esc(q.client)}</a> ${quoteTag(q.status)}`, `<button id="pdf">PDF</button><button id="xl">Excel</button>${b.join('')}`, `
  ${q.status === 'draft' && q.decision_note ? note('warn', `${t('returned')}: ${q.decision_note}`) : ''}${q.status === 'rejected' || q.status === 'superseded' ? (q.decision_note ? note('warn', `${t('reason')}: ${q.decision_note}`) : '') : ''}${edit && left ? note('', `${t('linesLeft')}: ${left}`) : ''}${q.status === 'pending_approval' && own && can('approve_quote') ? note('warn', t('ownQuote')) : ''}
  <div class="card"><dl class="kv"><div><dt>${t('date')}</dt><dd>${ltr(q.quote_date)}</dd></div><div><dt>${t('validUntil')}</dt><dd>${ltr(q.valid_until)}</dd></div><div><dt>${t('contractMonths')}</dt><dd>${q.contract_months}</dd></div><div><dt>${t('contractValue')}</dt><dd class="num">${money(q.contract_total)} ${t('sar')}</dd></div><div><dt>${t('preparedBy')}</dt><dd>${esc(q.created_by)}</dd></div><div><dt>${t('approvedBy')}</dt><dd>${esc(q.approved_by || '—')}</dd></div></dl></div>
  <div class="card"><h2>${t('feeDetails')}</h2>${priceTable(q.items, edit ? 'edit' : 'show')}</div>${totalsCard(q.totals, q)}${marginCard(q.margin)}`);
  const post = (u, body, msg) => e => act(e.target, async () => { await api('POST', `/api/quotes/${id}/${u}`, body); render(); }, msg);
  const bind = (k, f) => { if ($('#' + k)) $('#' + k).onclick = f; };
  bind('pdf', e => act(e.target, () => download(`/api/quotes/${id}/pdf`))); bind('xl', e => act(e.target, () => download(`/api/quotes/${id}/xlsx?lang=${LANG}`)));
  bind('all', () => ask(t('reviewAll'), [], async () => { await api('POST', `/api/quotes/${id}/items`, { ids: q.items.map(i => i.id), reviewed: true }); render(); }, t('confirm'), t('reviewAllText')));
  $$('[data-it]', host).forEach(c => { c.onchange = () => act(null, async () => { await api('POST', `/api/quotes/${id}/items`, { ids: [+c.dataset.it], reviewed: c.checked }); render(); }); });
  bind('sub', post('submit', undefined, t('submitted'))); bind('snd', post('send', undefined, t('saved')));
  bind('app', () => ask(t('approve'), [{ name: 'note', label: t('noteOptional'), type: 'textarea' }], async v => { await api('POST', `/api/quotes/${id}/approve`, { approve: true, note: v.note || null }); render(); }, t('approve'), t('approveText')));
  bind('rej', () => ask(t('return'), [{ name: 'note', label: t('reason'), type: 'textarea', required: 1 }], async v => { await api('POST', `/api/quotes/${id}/approve`, { approve: false, note: v.note }); render(); }));
  bind('wd', () => ask(t('withdraw'), [{ name: 'note', label: t('reason'), type: 'textarea' }], async v => { await api('POST', `/api/quotes/${id}/withdraw`, { note: v.note || null }); render(); }, t('withdraw')));
  bind('yes', () => ask(t('markAccepted'), [{ name: 'start', label: t('startDate'), type: 'date', required: 1 }, { name: 'note', label: t('noteOptional'), type: 'textarea' }], async v => { await api('POST', `/api/quotes/${id}/decision`, { accepted: true, start_date: v.start, note: v.note || null }); render(); }, t('confirm'), t('acceptText')));
  bind('no', () => ask(t('markRejected'), [{ name: 'note', label: t('reason'), type: 'textarea', required: 1 }], async v => { await api('POST', `/api/quotes/${id}/decision`, { accepted: false, note: v.note }); render(); }));
}

function acTab(h, d) {
  const kinds = ['note', 'call', 'email', 'meeting', 'whatsapp', 'other'], today = new Date().toLocaleDateString('en-CA');
  h.innerHTML = `${can('edit_client') ? `<form class="card"><h2>${t('addEntry')}</h2><div class="grid">${field({ name: 'kind', label: t('type'), required: 1, value: 'note', options: kinds.map(k => [k, t('c_' + k)]) })}${field({ name: 'occurred_on', label: t('date'), type: 'date', required: 1, value: today })}${field({ name: 'text', label: t('details'), type: 'textarea', required: 1, wide: 1 })}</div><button class="pri" style="margin-top:14px">${t('save')}</button></form>` : ''}
  <div class="card"><h2>${t('notesComms')}</h2>${d.activity.length ? `<ul class="time">${d.activity.map(a => `<li><strong>${t('c_' + a.kind)}</strong> · ${ltr(a.occurred_on)} <span class="small mute">${esc(a.user)}</span><div style="white-space:pre-wrap">${esc(a.text)}</div></li>`).join('')}</ul>` : `<div class="empty">${t('noRows')}</div>`}</div>`;
  if ($('form', h)) $('form', h).onsubmit = async e => { e.preventDefault(); if (await act($('.pri', h), () => api('POST', `/api/clients/${d.client.id}/activity`, formData(e.target)), t('saved'))) render(); };
}
