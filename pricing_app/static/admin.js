/* Pricing configuration, users and permissions, audit trail, account. */
'use strict';
const NO_PASSWORDS = !!window.MASAR_OFFLINE; // the one-file version opens without signing in
/* Settings the firm still has to enter: {tab: [{en, ar}]}. */
const configGaps = c => ({
  general: c.fields.filter(f => f.needed && c.settings[f.key] == null),
  services: Object.values(c.services).filter(s => s.fee == null).map(s => ({ en: `Fee: ${s.name_en}`, ar: `أتعاب: ${s.name_ar}` })),
  tiers: Object.entries(c.drivers).filter(([, d]) => !d.tiers.length).map(([k]) => ({ en: `Tiers: ${c.driver_info[k].en}`, ar: `شرائح: ${c.driver_info[k].ar}` })),
  complexity: [...c.levels.filter(l => l.price_multiplier == null).map(l => ({ en: `Multiplier: ${META.levels[l.level].en}`, ar: `معامل: ${META.levels[l.level].ar}` })), ...(c.complexity_approved ? [] : [{ en: 'Approval of the complexity rules', ar: 'اعتماد قواعد التعقيد' }])],
});
async function configView(host, tab = 'general') {
  const c = await api('GET', '/api/config'), tabs = [['general', t('cfgGeneral')], ['services', t('cfgServices')], ['tiers', t('cfgTiers')], ['complexity', t('cfgComplexity')], ['activities', t('cfgActivities')]];
  const open = Object.values(configGaps(c)).flat();
  host.innerHTML = page(t('pricingConfig'), t('cfgSub'), '', `${open.length ? `<details class="note warn"><summary><strong>${t('cfgOpen')}: ${open.length}</strong></summary>${list(open)}</details>` : note('ok', t('cfgComplete'))}<nav class="tabs">${tabs.map(([k, v]) => `<a href="#/config/${k}" class="${k === tab ? 'on' : ''}">${esc(v)}</a>`).join('')}</nav><div id="tab"></div>`);
  ({ general: cfgGeneral, services: cfgServices, tiers: cfgTiers, complexity: cfgComplexity, activities: cfgActivities }[tab] || cfgGeneral)($('#tab'), c);
}
function cfgGeneral(h, c) {
  const G = { pricing: t('g_pricing'), cost: t('g_cost'), quote: t('g_quote'), company: t('g_company') };
  h.innerHTML = `<form>${Object.entries(G).map(([g, title]) => `<div class="card"><h2>${title}</h2><div class="grid">${c.fields.filter(f => f.group === g).map(f => field({ name: f.key, label: L(f) + (f.needed ? ' *' : ''), value: c.settings[f.key], type: f.type === 'text' ? 'textarea' : 'text', wide: f.type === 'text', attrs: f.type === 'text' ? `dir="${f.key.endsWith('_ar') ? 'rtl' : 'ltr'}"` : f.type === 'line' ? '' : 'inputmode="decimal"', hint: f.key === 'vat_rate' ? t('vatRateHint') : f.key === 'min_monthly_fee' ? t('minHint') : f.key.startsWith('exclusions') || f.key.startsWith('assumptions') ? t('linesHint') : '' })).join('')}</div>${g === 'company' ? `<div class="acts" style="margin-top:14px"><button type="button" id="lg">${t('uploadLogo')}</button><span class="mute small">${c.settings.logo_path ? t('logoSet') : t('logoNone')}</span><input type="file" id="lf" hidden accept=".png,.jpg,.jpeg"></div>` : ''}</div>`).join('')}<button class="pri">${t('save')}</button></form>`;
  $('form', h).onsubmit = async e => { e.preventDefault(); const v = formData(e.target); delete v['']; if (await act($('form>.pri', h), () => api('PUT', '/api/config/settings', Object.fromEntries(c.fields.map(f => [f.key, v[f.key] || null]))), t('saved'))) render(); };
  $('#lg').onclick = () => $('#lf').click();
  $('#lf').onchange = e => act(null, async () => { const f = new FormData(); f.append('file', e.target.files[0]); await api('POST', '/api/config/logo', f); render(); }, t('uploaded'));
}
function cfgServices(h, c) {
  h.innerHTML = `<div class="card"><p class="mute">${t('svcHint')}</p><div class="scroll"><table><thead><tr><th>${t('service')}</th><th>${t('category')}</th><th class="n">${t('feePerTime')}</th><th class="n">${t('fixedHours')}</th></tr></thead><tbody>${Object.values(c.services).map(s => `<tr data-c="${s.code}"><td>${esc(L(s))}</td><td class="small mute">${t('cat_' + s.category)}</td><td><input class="n" name="fee" inputmode="decimal" value="${esc(s.fee ?? '')}" placeholder="${t('notSet')}" aria-label="${t('feePerTime')}: ${esc(L(s))}"></td><td><input class="n" name="fixed_hours" inputmode="decimal" value="${esc(s.fixed_hours ?? '')}" placeholder="${t('notSet')}" aria-label="${t('fixedHours')}: ${esc(L(s))}"></td></tr>`).join('')}</tbody></table></div><button class="pri" style="margin-top:16px">${t('save')}</button></div>`;
  $('.pri', h).onclick = async e => { const b = Object.fromEntries($$('[data-c]', h).map(r => [r.dataset.c, { fee: $('[name=fee]', r).value || null, fixed_hours: $('[name=fixed_hours]', r).value || null }])); if (await act(e.target, () => api('PUT', '/api/config/services', b), t('saved'))) render(); };
}
function cfgTiers(h, c) {
  h.innerHTML = `<p class="mute">${t('tierHint')}</p><div class="cols">${Object.entries(c.driver_info).map(([k, i]) => { const d = c.drivers[k]; return `<form class="card" data-d="${k}"><h2>${esc(L(i))} ${d.tiers.length ? '' : `<span class="tag warn">${t('notSet')}</span>`}</h2>
    <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(130px,1fr))">${field({ name: 'unit_size', label: `${t('ratePer')} (${isAr() ? i.unit_ar : i.unit_en})`, type: 'number', attrs: 'min="1"', required: 1, value: d.unit_size })}${field({ name: 'minutes_per_unit', label: t('minutesEach'), value: d.minutes_per_unit, attrs: `inputmode="decimal" placeholder="${t('notSet')}"` })}<label class="f"><span>${t('method')}</span><select name="method">${['graduated', 'volume'].map(m => `<option value="${m}" ${m === d.method ? 'selected' : ''}>${t('m_' + m)}</option>`).join('')}</select></label></div>
    <table style="margin:12px 0"><thead><tr><th>${t('from')}</th><th>${t('upTo')}</th><th>${t('rate')}</th><th></th></tr></thead><tbody></tbody></table><div class="acts"><button type="button" data-add>${t('addTier')}</button><button class="pri">${t('save')}</button></div></form>`; }).join('')}</div>`;
  $$('form', h).forEach(f => {
    const tiers = c.drivers[f.dataset.d].tiers.map(x => ({ to: x.to_qty ?? '', rate: x.rate })), body = $('tbody', f);
    const draw = () => { body.innerHTML = tiers.map((x, i) => `<tr><td class="num">${i ? (tiers[i - 1].to === '' ? '—' : num(+tiers[i - 1].to + 1)) : 1}</td><td><input type="number" min="1" data-i="${i}" data-k="to" value="${esc(x.to)}" placeholder="${t('noLimit')}" aria-label="${t('upTo')}"></td><td><input inputmode="decimal" data-i="${i}" data-k="rate" value="${esc(x.rate)}" aria-label="${t('rate')}"></td><td><button type="button" class="link" data-rm="${i}">${t('remove')}</button></td></tr>`).join('') || `<tr><td colspan="4" class="mute">${t('noTiers')}</td></tr>`; };
    body.oninput = e => { tiers[e.target.dataset.i][e.target.dataset.k] = e.target.value; };
    body.onchange = e => { if (e.target.dataset.k === 'to') { const n = body.rows[+e.target.dataset.i + 1]; if (n) n.cells[0].textContent = num(+e.target.value + 1); } };
    body.onclick = e => { if (e.target.dataset.rm) { tiers.splice(+e.target.dataset.rm, 1); draw(); } };
    $('[data-add]', f).onclick = () => { tiers.push({ to: '', rate: '' }); draw(); $$('input', body).at(-2).focus(); };
    f.onsubmit = async e => { e.preventDefault(); const v = formData(f); await act($('.pri', f), async () => { await api('PUT', `/api/config/drivers/${f.dataset.d}`, { method: v.method, unit_size: +v.unit_size, minutes_per_unit: v.minutes_per_unit || null, tiers: tiers.map(x => ({ to_qty: x.to === '' ? null : +x.to, rate: String(x.rate) })) }); const g = $('.tag', f); if (g) g.hidden = tiers.length > 0; }, t('saved')); };
    draw();
  });
}
function cfgComplexity(h, c) {
  const f = c.factors.map(x => ({ ...x })), ok = c.complexity_approved;
  const draw = () => {
    h.innerHTML = `${ok ? `<div class="note ok"><strong>${t('rulesApproved')} ${esc(ok.by)} – ${when(ok.at)}</strong></div>` : `<div class="note warn"><strong>${t('rulesProposed')}</strong><p style="margin:6px 0 10px">${t('rulesProposedText')}</p><button id="apv">${t('approveRules')}</button></div>`}
    <div class="card"><h2>${t('levels')}</h2><div class="scroll"><table><thead><tr><th>${t('level')}</th><th class="n">${t('fromScore')}</th><th class="n">${t('priceMultiplier')}</th><th class="n">${t('hoursMultiplier')}</th></tr></thead><tbody>${c.levels.map(l => `<tr data-l="${l.level}"><td>${esc(L(META.levels[l.level]))}</td>${['min_score', 'price_multiplier', 'hours_multiplier'].map(k => `<td><input class="n" data-k="${k}" inputmode="decimal" value="${esc(l[k] ?? '')}" placeholder="${t('notSet')}" aria-label="${t({ min_score: 'fromScore', price_multiplier: 'priceMultiplier', hours_multiplier: 'hoursMultiplier' }[k])}" ${k === 'min_score' && l.level === 'small' ? 'readonly' : ''}></td>`).join('')}</tr>`).join('')}</tbody></table></div><p class="small mute" style="margin-top:10px">${t('hoursMultHint')}</p></div>
    <div class="card"><h2>${t('factors')}</h2><p class="mute">${t('factorsHint')}</p><div class="scroll"><table><thead><tr><th>${t('factor')}</th><th class="n">${t('fromValue')}</th><th class="n">${t('points')}</th><th></th></tr></thead><tbody>${f.map((x, i) => `<tr><td><select data-i="${i}" data-k="metric" aria-label="${t('factor')}">${opts(META.metrics).map(([k, v]) => `<option value="${k}" ${k === x.metric ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></td>${['min_value', 'points'].map(k => `<td><input class="n" type="number" min="${k === 'points' ? 0 : 1}" data-i="${i}" data-k="${k}" value="${x[k]}" aria-label="${t(k === 'points' ? 'points' : 'fromValue')}"></td>`).join('')}<td><button class="link" data-rm="${i}">${t('remove')}</button></td></tr>`).join('')}</tbody></table></div><div class="acts" style="margin-top:14px"><button data-add>${t('addFactor')}</button><button class="pri">${t('save')}</button></div></div>`;
    if ($('#apv')) $('#apv').onclick = () => ask(t('approveRules'), [], async () => { await api('POST', '/api/config/complexity/approve'); render(); }, t('approve'), t('approveRulesText'));
  };
  const keep = () => $$('[data-l]', h).forEach(r => { const l = c.levels.find(x => x.level === r.dataset.l); $$('input', r).forEach(i => { l[i.dataset.k] = i.value; }); });
  h.onchange = e => { const i = e.target.dataset.i; if (i != null) f[i][e.target.dataset.k] = e.target.dataset.k === 'metric' ? e.target.value : +e.target.value; };
  h.onclick = async e => {
    const b = e.target;
    if (b.dataset.rm) { keep(); f.splice(+b.dataset.rm, 1); draw(); } else if (b.dataset.add != null) { keep(); f.push({ metric: 'transactions', min_value: 1, points: 1 }); draw(); }
    else if (b.matches('.pri')) { keep(); if (await act(b, () => api('PUT', '/api/config/complexity', { factors: f, levels: c.levels.map(l => ({ level: l.level, min_score: +l.min_score, price_multiplier: l.price_multiplier || null, hours_multiplier: String(l.hours_multiplier) })) }), t('saved'))) render(); }
  };
  draw();
}
function cfgActivities(h) {
  h.innerHTML = `<div class="card"><button id="aa" style="margin-bottom:12px">${t('addActivity')}</button><table><thead><tr><th>${t('nameAr')}</th><th>${t('nameEn')}</th><th>${t('inUse')}</th></tr></thead><tbody>${META.activities.map(a => `<tr><td>${esc(a.name_ar)}</td><td>${esc(a.name_en)}</td><td><input type="checkbox" data-a="${a.id}" ${a.active ? 'checked' : ''} aria-label="${esc(L(a))}"></td></tr>`).join('')}</tbody></table></div>`;
  const reload = async () => { META = await api('GET', '/api/meta'); render(); };
  $('#aa').onclick = () => ask(t('addActivity'), [{ name: 'name_ar', label: t('nameAr'), required: 1 }, { name: 'name_en', label: t('nameEn'), required: 1 }], async v => { await api('POST', '/api/activities', v); await reload(); });
  $$('[data-a]', h).forEach(c => { c.onchange = () => act(null, async () => { await api('PUT', `/api/activities/${c.dataset.a}?active=${c.checked}`); await reload(); }, t('saved')); });
}

async function usersView(host) {
  const d = await api('GET', '/api/users'), roles = META.roles.map(r => [r, t('r_' + r)]);
  host.innerHTML = page(t('users'), '', `<button class="pri" id="nu">${t('newUser')}</button>`, `<div class="card"><div class="scroll"><table><thead><tr><th>${t('personName')}</th><th>${t('username')}</th><th>${t('role')}</th><th>${t('active')}</th><th></th></tr></thead><tbody>${d.users.map(u => `<tr data-u="${u.id}"><td>${esc(person(u.full_name))}</td><td>${ltr(u.username)}</td><td><select data-k="role" ${u.id === ME.id ? 'disabled' : ''} aria-label="${t('role')}">${roles.map(([k, v]) => `<option value="${k}" ${k === u.role ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></td><td><input type="checkbox" data-k="active" ${u.active ? 'checked' : ''} ${u.id === ME.id ? 'disabled' : ''} aria-label="${t('active')}"></td><td>${u.id === ME.id || NO_PASSWORDS ? '' : `<button class="link" data-pw>${t('resetPassword')}</button>`}</td></tr>`).join('')}</tbody></table></div></div>
  <div class="card"><h2>${t('permissions')}</h2><p class="mute">${t('permHint')}</p><div class="scroll"><table><thead><tr><th>${t('permission')}</th><th>${t('r_admin')}</th>${['manager', 'accountant', 'sales'].map(r => `<th>${t('r_' + r)}</th>`).join('')}</tr></thead><tbody>${d.permissions.map(p => `<tr><td>${esc(L(p))}</td><td><input type="checkbox" checked disabled aria-label="${esc(L(p))} – ${t('r_admin')}"></td>${['manager', 'accountant', 'sales'].map(r => `<td><input type="checkbox" data-p="${p.code}" data-r="${r}" ${p[r] ? 'checked' : ''} ${p.code === 'manage_users' ? 'disabled' : ''} aria-label="${esc(L(p))} – ${t('r_' + r)}"></td>`).join('')}</tr>`).join('')}</tbody></table></div></div>`);
  $('#nu').onclick = () => ask(t('newUser'), [{ name: 'full_name', label: t('personName'), required: 1 }, { name: 'username', label: t('username'), required: 1, attrs: 'dir="ltr" autocomplete="off"' }, ...(NO_PASSWORDS ? [] : [{ name: 'password', label: t('password'), type: 'password', required: 1, attrs: 'minlength="8" autocomplete="new-password"' }]), { name: 'role', label: t('role'), required: 1, options: roles }], async v => { await api('POST', '/api/users', NO_PASSWORDS ? { ...v, password: crypto.randomUUID() } : v); META = await api('GET', '/api/meta'); render(); });
  host.onchange = async e => {
    const x = e.target, u = x.closest('[data-u]');
    const ok = u ? await act(null, () => api('PUT', `/api/users/${u.dataset.u}`, { [x.dataset.k]: x.type === 'checkbox' ? x.checked : x.value }), t('saved')) : x.dataset.p ? await act(null, () => api('PUT', '/api/permissions', { role: x.dataset.r, permission: x.dataset.p, allowed: x.checked }), t('saved')) : true;
    if (!ok) render();
  };
  $$('[data-pw]', host).forEach(b => { b.onclick = () => ask(t('resetPassword'), [{ name: 'password', label: t('newPassword'), type: 'password', required: 1, attrs: 'minlength="8" autocomplete="new-password"' }], v => api('PUT', `/api/users/${b.closest('[data-u]').dataset.u}`, v)); });
}
async function auditTable(h, clientId, search = '') {
  const qs = new URLSearchParams({ lang: LANG, ...(clientId ? { client_id: clientId } : {}), ...(search ? { search } : {}) }), rows = await api('GET', `/api/audit?${qs}`);
  h.innerHTML = `<div class="card"><form class="filters"><input type="search" name="s" value="${esc(search)}" placeholder="${t('searchAudit')}" aria-label="${t('searchAudit')}"><button>${t('search')}</button><button type="button" id="ax">${t('exportExcel')}</button></form>${rows.length ? `<div class="scroll"><table><thead><tr><th>${t('time')}</th><th>${t('user')}</th>${clientId ? '' : `<th>${t('client')}</th>`}<th>${t('action')}</th><th>${t('before')}</th><th>${t('after')}</th></tr></thead><tbody>${rows.map(r => `<tr><td class="small">${when(r.ts)}</td><td><bdi>${esc(r.user)}</bdi></td>${clientId ? '' : `<td>${esc(r.client || '—')}</td>`}<td>${esc(r.action)}${r.field ? `<div class="small mute">${esc(r.field)}</div>` : ''}${r.note ? `<div class="small mute">${esc(r.note)}</div>` : ''}</td>${[r.before, r.after].map(v => `<td class="small"><bdi>${esc(v.length > 160 ? v.slice(0, 160) + '…' : v)}</bdi></td>`).join('')}</tr>`).join('')}</tbody></table></div><p class="small mute" style="margin-top:10px">${t('auditLimit')}</p>` : `<div class="empty">${t('noRows')}</div>`}</div>`;
  $('form', h).onsubmit = e => { e.preventDefault(); auditTable(h, clientId, formData(e.target).s); };
  $('#ax').onclick = e => act(e.target, () => download(`/api/reports/audit.xlsx?${qs}`));
}
async function auditView(host) { host.innerHTML = page(t('audit'), t('auditSub'), '', '<div id="tab"></div>'); await auditTable($('#tab')); }
function accountView(host) {
  const box = 'class="card" style="max-width:420px;display:grid;gap:14px"';
  host.innerHTML = page(t('account'), esc(person(ME.full_name)), '', `<form id="nm" ${box}>${field({ name: 'full_name', label: t('yourName'), required: 1, value: person(ME.full_name), attrs: 'maxlength="120"' })}<button class="pri">${t('save')}</button></form>
  ${NO_PASSWORDS ? '' : `<form id="pw" ${box}><h2 style="margin:0">${t('changePassword')}</h2>${field({ name: 'old', label: t('currentPassword'), type: 'password', required: 1, attrs: 'autocomplete="current-password"' })}${field({ name: 'new', label: t('newPassword'), type: 'password', required: 1, attrs: 'minlength="8" autocomplete="new-password"' })}<button class="pri">${t('save')}</button></form>`}`);
  $('#nm').onsubmit = async e => { e.preventDefault(); if (await act($('#nm .pri'), () => api('PUT', '/api/me', formData(e.target)), t('saved'))) await boot(); };
  if ($('#pw')) $('#pw').onsubmit = async e => { e.preventDefault(); if (await act($('#pw .pri'), () => api('POST', '/api/me/password', formData(e.target)), t('saved'))) e.target.reset(); };
}
