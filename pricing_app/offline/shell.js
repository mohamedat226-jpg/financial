/* Hosts the app's Python code in this page (Pyodide) and answers its /api calls. Data is kept in this browser's IndexedDB. */
'use strict';
const OFF = {
  loading: ['Starting the program…', 'جارٍ تشغيل البرنامج…'], restore: ['Restore a backup', 'استعادة نسخة احتياطية'], pick: ['Choose the user', 'اختر المستخدم'], switch: ['Switch user', 'تبديل المستخدم'],
  replace: ['The backup replaces all data now in this browser. A copy of the current data is saved to your downloads first.', 'ستحل النسخة الاحتياطية محل جميع البيانات الحالية في هذا المتصفح، وستُحفظ أولًا نسخة من البيانات الحالية في مجلد التنزيلات.'],
  badBackup: ['This file is not a backup of this program', 'هذا الملف ليس نسخة احتياطية من البرنامج'], bar: ['Data is saved in this browser only.', 'البيانات محفوظة في هذا المتصفح فقط.'], backup: ['Save a backup', 'حفظ نسخة احتياطية'],
  never: ['No backup yet', 'لا توجد نسخة احتياطية بعد'], last: ['Last backup:', 'آخر نسخة:'], other: ['The program is already open in another tab. Use that tab, or close it and reload this page.', 'البرنامج مفتوح في نافذة أخرى. استخدمها، أو أغلقها ثم أعد تحميل هذه الصفحة.'],
  old: ['This browser cannot run the program. Use a recent Chrome or Edge on a computer.', 'هذا المتصفح لا يستطيع تشغيل البرنامج. استخدم إصدارًا حديثًا من Chrome أو Edge على الكمبيوتر.'],
  noSave: ['The browser refused to save the last change. Save a backup now and free up disk space.', 'رفض المتصفح حفظ آخر تغيير. احفظ نسخة احتياطية الآن ووفّر مساحة على القرص.'],
  noLink: ['Client links need the program on a server. Fill in the questionnaire here with the client instead.', 'روابط العملاء تحتاج إلى تشغيل البرنامج على خادم. عبّئ الاستبيان هنا مع العميل بدلًا من ذلك.'],
};
window.I18N.logout = OFF.switch;
for (const k in OFF) window.I18N['off_' + k] = OFF[k];
const ot = k => t('off_' + k);

/* PBKDF2-HMAC-SHA256, 32-byte output. */
window.masarPbkdf2 = (pwHex, saltHex, iterations) => {
  const K = new Int32Array(64), H0 = new Int32Array(8), W = new Int32Array(64), bytes = h => Uint8Array.from(h.match(/../g) || [], x => parseInt(x, 16));
  for (let n = 2, i = 0; i < 64; n++) { let p = true; for (let d = 2; d * d <= n; d++) if (n % d === 0) { p = false; break; } if (!p) continue; const f = x => ((x - Math.floor(x)) * 4294967296) | 0; if (i < 8) H0[i] = f(Math.sqrt(n)); K[i++] = f(Math.cbrt(n)); }
  const compress = (h, m, out) => {
    for (let i = 0; i < 16; i++) W[i] = m[i];
    for (let i = 16; i < 64; i++) { const x = W[i - 15], y = W[i - 2]; W[i] = (W[i - 16] + W[i - 7] + ((x >>> 7 | x << 25) ^ (x >>> 18 | x << 14) ^ x >>> 3) + ((y >>> 17 | y << 15) ^ (y >>> 19 | y << 13) ^ y >>> 10)) | 0; }
    let [a, b, c, d, e, f, g, k] = h;
    for (let i = 0; i < 64; i++) {
      const p = (k + ((e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7)) + (e & f ^ ~e & g) + K[i] + W[i]) | 0, q = (((a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10)) + (a & b ^ a & c ^ b & c)) | 0;
      k = g; g = f; f = e; e = (d + p) | 0; d = c; c = b; b = a; a = (p + q) | 0;
    }
    const s = [a, b, c, d, e, f, g, k]; for (let i = 0; i < 8; i++) out[i] = (h[i] + s[i]) | 0;
  };
  /* hash of (64-byte block already absorbed in `state`) + msg */
  const finish = (state, msg) => { const n = Math.ceil((msg.length + 9) / 64) * 64, b = new Uint8Array(n), v = new DataView(b.buffer), h = Int32Array.from(state.h), m = new Int32Array(16); b.set(msg); b[msg.length] = 128; v.setUint32(n - 4, (state.n + msg.length) * 8); for (let o = 0; o < n; o += 64) { for (let i = 0; i < 16; i++) m[i] = v.getInt32(o + i * 4); compress(h, m, h); } return h; };
  const pack = h => { const b = new Uint8Array(32), v = new DataView(b.buffer); h.forEach((x, i) => v.setInt32(i * 4, x)); return b; };
  let key = bytes(pwHex); if (key.length > 64) key = pack(finish({ h: H0, n: 0 }, key));
  const pad = x => { const b = new Uint8Array(64).fill(x), v = new DataView(b.buffer), m = new Int32Array(16), h = new Int32Array(8); key.forEach((k, i) => { b[i] ^= k; }); for (let i = 0; i < 16; i++) m[i] = v.getInt32(i * 4); compress(H0, m, h); return h; };
  const inner = pad(0x36), outer = pad(0x5c), salt = bytes(saltHex), first = new Uint8Array(salt.length + 4); first.set(salt); first[salt.length + 3] = 1;
  let u = finish({ h: outer, n: 64 }, pack(finish({ h: inner, n: 64 }, first)));
  const out = Int32Array.from(u), m = new Int32Array(16); m[8] = 0x80000000 | 0; m[15] = 96 * 8;
  for (let i = 1; i < iterations; i++) { m.set(u); compress(inner, m, u); m.set(u); compress(outer, m, u); for (let j = 0; j < 8; j++) out[j] ^= u[j]; }
  return [...pack(out)].map(x => x.toString(16).padStart(2, '0')).join('');
};

let py, bridge, saving = Promise.resolve(), dirty = false;
const HOST = 'https://masar.local/', realFetch = window.fetch.bind(window);
async function part(name) {
  const e = document.querySelector(`script[data-part="${name}"]`), raw = Uint8Array.from(atob(e.textContent.trim()), c => c.charCodeAt(0)); e.remove();
  return new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
}
const mime = n => n.endsWith('.wasm') ? 'application/wasm' : 'application/octet-stream';
function persist() {
  dirty = true;
  const run = () => new Promise((ok, no) => { bridge.settle(); py.FS.syncfs(false, e => e ? no(e) : ok()); });
  saving = saving.catch(() => {}).then(run);
  const mine = saving; return mine.then(() => { if (mine === saving) dirty = false; });
}
const bytesOf = p => { const u = p.toJs(); p.destroy?.(); return u; };
window.fetch = async (url, opts = {}) => {
  const s = String(url?.url || url);
  if (s.startsWith(HOST)) { const n = s.slice(HOST.length); return new Response(await part(n), { headers: { 'Content-Type': mime(n) } }); }
  if (!s.startsWith('/api/')) return realFetch(url, opts);
  if (/^\/api\/clients\/\d+\/link$/.test(s) && opts.method === 'POST') return Response.json({ detail: { en: OFF.noLink[0], ar: OFF.noLink[1] } }, { status: 409 });
  const q = new Request(HOST.slice(0, -1) + s, opts), u = new URL(q.url), body = new Uint8Array(await q.arrayBuffer());
  const r = await bridge.handle(q.method, decodeURIComponent(u.pathname), u.search.slice(1), JSON.stringify([...q.headers]), body);
  const head = JSON.parse(r.get(0)), data = bytesOf(r.get(1)); r.destroy();
  if (q.method !== 'GET') { try { await persist(); } catch { toast(ot('noSave'), true); } }
  return new Response(head.status === 204 ? null : data, { status: head.status, headers: head.headers });
};
window.addEventListener('beforeunload', e => { if (dirty) e.preventDefault(); });

const panel = html => { root().innerHTML = `<div class="login"><form><div><img src="/static/logo.png" alt=""><h1>${t('brand')}</h1><p class="mute" style="margin:4px 0 0">${t('brandSub')}</p></div>${html}</form></div>`; $('form').onsubmit = e => e.preventDefault(); };
function saveBackup() {
  const r = bridge.make_backup(), name = JSON.parse(r.get(0)).name, a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([bytesOf(r.get(1))])); r.destroy(); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000); store.set('masar_backup', new Date().toISOString()); bar();
}
function restoreBackup(file) {
  const d = dialog(`<h2>${ot('restore')}</h2><p>${ot('replace')}</p><div class="acts"><button class="pri" data-go>${ot('restore')}</button><button data-x>${t('cancel')}</button></div>`);
  $('[data-x]', d).onclick = () => d.close();
  $('[data-go]', d).onclick = async e => {
    e.target.disabled = true;
    saveBackup();
    const data = new Uint8Array(await file.arrayBuffer());
    try { bridge.restore(data); } catch (x) { console.error(x); d.close(); return toast(ot('badBackup'), true); }
    await persist(); store.set('masar_token', null); store.set('masar_user', null); location.hash = ''; location.reload();
  };
}
function bar() {
  let b = $('#offbar'); if (!b) { b = document.createElement('div'); b.id = 'offbar'; document.body.append(b); }
  const last = store.get('masar_backup');
  b.innerHTML = `<span>${ot('bar')} ${last ? `${ot('last')} ${when(last)}` : ot('never')}</span><button data-save>${ot('backup')}</button><button data-restore>${ot('restore')}</button><input type="file" id="rf" accept=".gz" hidden>`;
  $('[data-save]', b).onclick = e => act(e.target, async () => saveBackup());
  $('[data-restore]', b).onclick = () => $('#rf').click();
  $('#rf').onchange = e => { const f = e.target.files[0]; e.target.value = ''; if (f) restoreBackup(f); };
}
const flip = flipLang; flipLang = () => { flip(); if ($('#offbar')) bar(); };
/* There are no passwords in this version: the page opens as the last user, and "Switch user" lists the others. */
async function openAs(id) { store.set('masar_token', bridge.open_session(id)); store.set('masar_user', id); await persist(); await boot(); }
loginView = () => {
  panel(`<h2 style="margin:0">${ot('pick')}</h2>${JSON.parse(bridge.users()).map(u => `<button type="button" data-u="${u.id}">${esc(person(u.full_name))} – ${t('r_' + u.role)}</button>`).join('')}<button type="button" class="link" id="lang">${isAr() ? 'English' : 'العربية'}</button>`);
  $('#lang').onclick = () => { flipLang(); loginView(); };
  $$('[data-u]').forEach(b => { b.onclick = () => { location.hash = ''; openAs(+b.dataset.u); }; });
};
async function startOffline() {
  panel(`<p id="ld" role="status">${ot('loading')}</p>`);
  if (typeof DecompressionStream === 'undefined' || !window.indexedDB) { $('#ld').textContent = ot('old'); return; }
  if (navigator.locks) { const free = await new Promise(ok => navigator.locks.request('masar-pricing', { ifAvailable: true }, l => { ok(!!l); return l ? new Promise(() => {}) : null; })); if (!free) { $('#ld').textContent = ot('other'); return; } }
  try {
    const mod = URL.createObjectURL(new Blob([await part('pyodide.asm.mjs')], { type: 'text/javascript' }));
    const lock = new TextDecoder().decode(await part('pyodide-lock.json'));
    py = await loadPyodide({ indexURL: HOST, lockFileContents: lock, createPyodideModule: (await import(mod)).default, checkIntegrity: false });
    await py.loadPackage([...document.querySelectorAll('script[data-part$=".whl"]')].map(e => HOST + e.dataset.part), { checkIntegrity: false });
    py.unpackArchive(await part('app.zip'), 'zip', { extractDir: '/app' });
    py.FS.mkdir('/data'); py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data');
    await new Promise((ok, no) => py.FS.syncfs(true, e => e ? no(e) : ok()));
    py.runPython("import sys; sys.path.insert(0, '/app')");
    bridge = py.pyimport('pricing_app.offline.bridge');
  } catch (e) { console.error(e); $('#ld').textContent = ot('old'); return; }
  bridge.start(); await persist();
  navigator.storage?.persist?.(); bar();
  try { await api('GET', '/api/me'); } catch { const all = JSON.parse(bridge.users()), last = all.find(u => u.id === +store.get('masar_user')); return openAs((last || all[0]).id); }
  await boot();
}
document.removeEventListener('DOMContentLoaded', boot);
document.addEventListener('DOMContentLoaded', startOffline);
