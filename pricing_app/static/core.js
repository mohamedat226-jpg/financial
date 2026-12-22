/* Shared helpers: language, API calls, dialogs, tables and the questionnaire form (used by staff and by the client link). */
'use strict';
const store = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* private mode */ } } };
let LANG = store.get('masar_lang') === 'en' ? 'en' : 'ar';
const isAr = () => LANG === 'ar';
const t = k => (window.I18N[k] || [k, k])[isAr() ? 1 : 0];
const L = o => !o ? '—' : (o[LANG] ?? o['name_' + LANG] ?? '—');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = v => v == null ? '—' : Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num = v => v == null ? '—' : Number(v).toLocaleString('en-US', { maximumFractionDigits: 2 });
const when = s => s ? `<bdi style="white-space:nowrap">${new Date(s).toLocaleString(isAr() ? 'ar-SA-u-ca-gregory-nu-latn' : 'en-GB', { day: 'numeric', month: 'long', year: 'numeric', hour: 'numeric', minute: '2-digit' })}</bdi>` : '—';
const pct = v => ltr(num(v) + '%');
const person = n => n === 'System Administrator' ? t('r_admin') : n; // name given to the first user until they enter their own
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const ltr = s => `<bdi dir="ltr">${esc(s ?? '—')}</bdi>`;
const root = () => $('#root');
function applyLang() { document.documentElement.lang = LANG; document.documentElement.dir = isAr() ? 'rtl' : 'ltr'; }
function flipLang() { LANG = isAr() ? 'en' : 'ar'; store.set('masar_lang', LANG); applyLang(); }
applyLang();
/* Browser validation messages follow the browser's language, so the page supplies its own. */
function invalidText(el) {
  const v = el.validity;
  return v.valueMissing ? t('v_required') : v.rangeUnderflow ? `${t('v_min')} ${el.min}` : v.rangeOverflow ? `${t('v_max')} ${el.max}` : v.badInput || v.stepMismatch ? t('v_number') : v.tooShort ? `${t('v_short')} ${el.minLength}` : t('v_bad');
}
document.addEventListener('invalid', e => { e.target.setCustomValidity(''); e.target.setCustomValidity(invalidText(e.target)); }, true);
for (const k of ['input', 'change']) document.addEventListener(k, e => e.target.setCustomValidity?.(''), true);

let toastTimer;
function toast(msg, bad) { const e = $('#toast'); e.textContent = msg; e.className = 'toast' + (bad ? ' bad' : ''); e.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { e.hidden = true; }, bad ? 7000 : 3000); }

class ApiError extends Error { constructor(status, d) { super(L(d)); this.status = status; this.items = d.items || []; } }
let authHeaders = () => ({});
async function api(method, url, body) {
  const headers = authHeaders(), form = body instanceof FormData;
  if (body !== undefined && !form) headers['Content-Type'] = 'application/json';
  let r;
  try { r = await fetch(url, { method, headers, body: body === undefined ? undefined : form ? body : JSON.stringify(body) }); }
  catch { throw new ApiError(0, { en: 'Cannot reach the server', ar: 'تعذر الاتصال بالخادم' }); }
  if (!r.ok) {
    let d = {}; try { d = (await r.json()).detail; } catch { /* not JSON */ }
    throw new ApiError(r.status, d?.en ? d : { en: `Server error (${r.status})`, ar: `خطأ في الخادم (${r.status})` });
  }
  return r.headers.get('content-type')?.startsWith('application/json') ? r.json() : r;
}
async function download(url) {
  const r = await api('GET', url), a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob());
  const cd = r.headers.get('content-disposition') || '', utf = cd.match(/filename\*=utf-8''([^;]+)/i);
  a.download = utf ? decodeURIComponent(utf[1]) : (cd.match(/filename="([^"]+)"/)?.[1] || 'file');
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
const list = xs => `<ul>${xs.map(x => `<li>${esc(L(x))}</li>`).join('')}</ul>`;
const note = (kind, title, items) => `<div class="note ${kind}"><strong>${esc(title)}</strong>${items?.length ? list(items) : ''}</div>`;

/* Run an async action from a button: disables it, shows errors with their details. */
async function act(btn, fn, done) {
  if (btn) btn.disabled = true;
  try { await fn(); if (done) toast(done); return true; }
  catch (e) { if (!(e instanceof ApiError)) throw e; e.items.length ? showItems(e.message, e.items) : toast(e.message, true); return false; }
  finally { if (btn) btn.disabled = false; }
}
function dialog(html) {
  const d = document.createElement('dialog'); d.innerHTML = html; document.body.append(d);
  d.addEventListener('close', () => d.remove()); d.showModal(); return d;
}
function showItems(title, items) { const d = dialog(`<h2>${esc(title)}</h2><div class="note warn">${list(items)}</div><button class="pri">${t('close')}</button>`); $('button', d).onclick = () => d.close(); }

function field(f) {
  const v = f.value ?? '', id = `name="${f.name}" ${f.required ? 'required' : ''} ${f.attrs || ''}`;
  let c;
  if (f.options) c = `<select ${id}><option value="">${t('choose')}</option>${f.options.map(([k, x]) => `<option value="${esc(k)}" ${String(k) === String(v) ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`;
  else if (f.type === 'textarea') c = `<textarea ${id}>${esc(v)}</textarea>`;
  else c = `<input type="${f.type || 'text'}" ${id} value="${esc(v)}">`;
  return `<label class="f ${f.wide ? 'wide' : ''}"><span>${esc(f.label)}</span>${c}${f.hint ? `<span class="small mute">${esc(f.hint)}</span>` : ''}</label>`;
}
const formData = f => Object.fromEntries([...new FormData(f)].map(([k, v]) => [k, typeof v === 'string' ? v.trim() : v]));
/* Dialog with fields; submit(values) runs on OK and the dialog stays open when it fails. */
function ask(title, fields, submit, ok, text) {
  const d = dialog(`<h2>${esc(title)}</h2>${text ? `<p>${esc(text)}</p>` : ''}<form>${fields.map(field).join('')}<div class="acts"><button class="pri" type="submit">${esc(ok || t('save'))}</button><button type="button" data-x>${t('cancel')}</button></div></form>`);
  $('[data-x]', d).onclick = () => d.close();
  $('form', d).onsubmit = async e => { e.preventDefault(); if (await act($('.pri', d), () => submit(formData(e.target)))) d.close(); };
}

/* ---- questionnaire form ---- */
const Q = { step: null };
function applies(q, a, by) { return q.when.every(([p, v]) => a[p] === v && applies(by[p], a, by)); }
/* cfg: {questions, sections, answers, banks, scope(q)->critical?, save(patch), extra:[{id,label,html,bind}], done:{label,run}} */
function questionnaire(host, cfg) {
  const by = Object.fromEntries(cfg.questions.map(q => [q.id, q])), a = cfg.answers;
  const steps = [...(cfg.extra || []).map(x => x.id), ...Object.keys(cfg.sections)];
  if (!steps.includes(Q.step)) Q.step = steps[0];
  let pending = {}, bankDirty = false, timer, chain = Promise.resolve();
  const state = m => { const s = $('#saveState', host); if (s) s.textContent = m; };
  const flush = () => {
    clearTimeout(timer);
    if (!Object.keys(pending).length && !bankDirty) return chain;
    const patch = { answers: pending }; if (bankDirty) patch.banks = cfg.banks;
    const mine = pending, mineBank = bankDirty; pending = {}; bankDirty = false;
    chain = chain.then(() => cfg.save(patch)).then(() => state(t('saved')), e => { pending = { ...mine, ...pending }; bankDirty ||= mineBank; state(t('notSaved')); toast(e.message, true); });
    return chain;
  };
  const queue = () => { state(t('saving')); clearTimeout(timer); timer = setTimeout(flush, 700); };
  const set = (id, v) => { v == null ? delete a[id] : a[id] = v; pending[id] = v; queue(); };
  const open = sec => cfg.questions.filter(q => q.section === sec && applies(q, a, by) && a[q.id] == null).length;

  const input = q => {
    const v = a[q.id];
    if (q.type === 'bool') return `<div class="yn" data-yn="${q.id}" role="group"><button type="button" data-v="1" aria-pressed="${v === true}" class="${v === true ? 'on' : ''}">${t('yes')}</button><button type="button" data-v="0" aria-pressed="${v === false}" class="${v === false ? 'on' : ''}">${t('no')}</button></div>`;
    if (q.type === 'select') return `<select data-a="${q.id}"><option value="">${t('choose')}</option>${q.options.map(([k, en, ar]) => `<option value="${esc(k)}" ${k === v ? 'selected' : ''}>${esc(isAr() ? ar : en)}</option>`).join('')}</select>`;
    const one = (id, val, min, ph) => `<input data-a="${id}" type="${q.type === 'int' ? 'number' : q.type}" ${q.type === 'int' ? `min="${min}" step="1" inputmode="numeric"` : 'maxlength="500"'} value="${esc(val ?? '')}" placeholder="${esc(ph || '')}" aria-label="${esc(ph || L(q))}">`;
    return one(q.id, v, q.min) + (q.peak ? `<div class="grid" style="gap:8px;margin-top:8px;grid-template-columns:1fr 1fr">${one(q.id + '_peak', a[q.id + '_peak'], 1, t('peakVolume'))}${one(q.id + '_peak_months', a[q.id + '_peak_months'], 1, t('peakMonths'))}</div>` : '');
  };
  const banks = () => {
    const tot = cfg.banks.reduce((s, b) => s + (b.incoming || 0) + (b.outgoing || 0), 0), full = cfg.banks.every(b => b.incoming != null && b.outgoing != null);
    return `<h3>${t('bankTable')}</h3><p class="small mute">${t('bankHint')}</p><div class="scroll"><table><thead><tr><th>${t('bankName')}</th><th>${t('last4')}</th><th>${t('currency')}</th><th class="n">${t('incoming')}</th><th class="n">${t('outgoing')}</th><th class="n">${t('movTotal')}</th><th></th></tr></thead><tbody>
    ${cfg.banks.map((b, i) => `<tr data-b="${i}">${['bank_name', 'account_masked', 'currency'].map(k => `<td><input data-k="${k}" value="${esc(b[k] ?? '')}" ${k === 'currency' ? 'maxlength="3" size="4" dir="ltr"' : k === 'account_masked' ? 'maxlength="8" size="6" dir="ltr"' : ''} aria-label="${t({ bank_name: 'bankName', account_masked: 'last4', currency: 'currency' }[k])}"></td>`).join('')}${['incoming', 'outgoing'].map(k => `<td><input class="n" type="number" min="0" step="1" data-k="${k}" value="${b[k] ?? ''}" aria-label="${t(k)}"></td>`).join('')}<td class="n">${b.incoming == null || b.outgoing == null ? '—' : num(b.incoming + b.outgoing)}</td><td><button type="button" class="link" data-delbank="${i}">${t('remove')}</button></td></tr>`).join('')}
    ${cfg.banks.length ? `<tr class="sum"><td colspan="5">${t('total')} <span data-inc ${full ? 'hidden' : ''}>(${t('incomplete')})</span></td><td class="n">${num(tot)}</td><td></td></tr>` : ''}</tbody></table></div><button type="button" data-addbank style="margin-top:10px">${t('addBank')}</button>`;
  };
  const draw = () => {
    const i = steps.indexOf(Q.step), ex = (cfg.extra || []).find(x => x.id === Q.step);
    const qs = cfg.questions.filter(q => q.section === Q.step && applies(q, a, by));
    host.innerHTML = `<div class="wiz"><nav class="steps card" style="padding:8px" aria-label="${t('questionnaire')}">${steps.map(s => { const e = (cfg.extra || []).find(x => x.id === s), n = e ? 0 : open(s); return `<button type="button" data-step="${s}" class="${s === Q.step ? 'on' : ''}" ${s === Q.step ? 'aria-current="step"' : ''}><span>${esc(e ? e.label : L(cfg.sections[s]))}</span><span class="num small">${e ? '' : n || '✓'}</span></button>`; }).join('')}</nav>
    <section class="card"><div class="head" style="margin:0 0 6px"><h2 style="margin:0">${esc(ex ? ex.label : L(cfg.sections[Q.step]))}</h2><span class="small mute" id="saveState" role="status"></span></div>
    ${ex ? ex.html() : `<p class="small mute">${t('missingHint')}</p>` + qs.map(q => `<div class="q ${q.when.length ? 'sub' : ''}"><div>${esc(L(q))}${cfg.scope(q) ? `<span class="req">${t('essential')}</span>` : ''}</div><div>${input(q)}</div></div>`).join('') + (Q.step === 'bank' ? banks() : '')}
    <div class="acts" style="margin-top:20px">${i > 0 ? `<button type="button" data-step="${steps[i - 1]}">${t('previous')}</button>` : ''}${i < steps.length - 1 ? `<button type="button" class="pri" data-step="${steps[i + 1]}">${t('next')}</button>` : cfg.done ? `<button type="button" class="pri" data-done>${esc(cfg.done.label)}</button>` : ''}</div></section></div>`;
    ex?.bind?.($('section', host), draw);
  };
  host.onclick = async e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.step) { flush(); Q.step = b.dataset.step; draw(); if (matchMedia('(max-width:1000px)').matches) $('section', host).scrollIntoView(); }
    else if (b.dataset.v) { const id = b.parentNode.dataset.yn, v = b.dataset.v === '1'; set(id, a[id] === v ? null : v); draw(); state(t('saving')); $(`[data-yn="${id}"] [data-v="${b.dataset.v}"]`, host)?.focus(); }
    else if (b.dataset.addbank != null) { cfg.banks.push({ bank_name: '', account_masked: '', currency: 'SAR', incoming: null, outgoing: null }); draw(); }
    else if (b.dataset.delbank) { cfg.banks.splice(+b.dataset.delbank, 1); bankDirty = true; draw(); queue(); }
    else if (b.dataset.done != null) { await flush(); await act(b, cfg.done.run); }
  };
  host.onchange = e => {
    const el = e.target, tr = el.closest('[data-b]');
    const int = () => el.value === '' ? null : Number(el.value);
    if (tr) {
      const row = cfg.banks[+tr.dataset.b], k = el.dataset.k; row[k] = el.type === 'number' ? int() : el.value.trim();
      if (!el.checkValidity()) return toast(invalidText(el), true);
      if (el.type === 'number') {   // refresh the totals in place so the keyboard focus is not lost
        $('td:nth-child(6)', tr).textContent = row.incoming == null || row.outgoing == null ? '—' : num(row.incoming + row.outgoing);
        $('[data-inc]', host).hidden = cfg.banks.every(b => b.incoming != null && b.outgoing != null);
        $('.sum td.n', host).textContent = num(cfg.banks.reduce((s, b) => s + (b.incoming || 0) + (b.outgoing || 0), 0));
      }
      if (cfg.banks.every(b => b.bank_name && /^[A-Za-z]{3}$/.test(b.currency))) { bankDirty = true; queue(); } else state(t('bankNeedsName'));
    } else if (el.dataset.a) {
      if (!el.checkValidity()) return toast(invalidText(el), true);
      set(el.dataset.a, el.type === 'number' ? int() : el.value.trim() || null);
      if (el.tagName === 'SELECT') { draw(); state(t('saving')); $(`[data-a="${el.dataset.a}"]`, host)?.focus(); }
    }
  };
  draw();
  return { flush };
}
