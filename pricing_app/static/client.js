/* Client-facing questionnaire opened from a private link (/q#token). The token travels only in a header. */
'use strict';
const TOKEN = location.hash.slice(1);
authHeaders = () => ({ 'X-Link-Token': TOKEN });
const wrap = html => { root().innerHTML = `<main style="margin:auto"><div class="head"><div><img src="/static/logo.png" class="mark" alt=""><p class="mute" style="margin:0">${t('firmName')}</p><h1 id="ttl">${t('clientTitle')}</h1></div><button id="lang">${isAr() ? 'English' : 'العربية'}</button></div>${html}</main>`; $('#lang').onclick = () => { flipLang(); start(); }; };
async function start() {
  let d;
  try { d = await api('GET', '/api/public/questionnaire'); } catch (e) { return wrap(`<div class="card empty">${esc(e.message)}</div>`); }
  wrap(`<p>${esc(d.client)}</p><p class="mute">${t('clientIntro')}</p><div id="host"></div>`);
  questionnaire($('#host'), { ...d, scope: () => false, save: p => api('PUT', '/api/public/questionnaire', p),
    done: { label: t('submitAnswers'), run: async () => { await api('POST', '/api/public/questionnaire/submit'); wrap(`<div class="card empty"><h2>${t('thanks')}</h2></div>`); } } });
}
document.addEventListener('DOMContentLoaded', start);
