/* Session, navigation and routing. */
'use strict';
authHeaders = () => { const k = store.get('masar_token'); return k ? { Authorization: 'Bearer ' + k } : {}; };
const NAV = [['dashboard', () => t('dashboard'), () => true], ['clients', () => t('clients'), () => true], ['quotes', () => t('quotes'), () => can('view_quotes')], ['config', () => t('pricingConfig'), () => can('manage_pricing')], ['users', () => t('users'), () => can('manage_users')], ['audit', () => t('audit'), () => can('view_audit')]];
const VIEWS = { dashboard: dashboardView, clients: clientsView, client: clientView, quotes: quotesView, quote: quoteView, config: configView, users: usersView, audit: auditView, account: accountView };
let seq = 0;
async function render() {
  const mine = ++seq;
  await window.leaveForm?.(); window.leaveForm = null;
  const [path, query] = (location.hash.slice(2) || 'dashboard').split('?'), [name, ...args] = path.split('/'), view = VIEWS[name] || dashboardView, on = { client: 'clients', quote: 'quotes' }[name] || name;
  charts.forEach(c => c.destroy()); charts = [];
  root().innerHTML = `<div class="shell"><nav class="side"><div class="brand"><img src="/static/logo.png" alt="">${t('brand')}<small>${t('brandSub')}</small></div>${NAV.filter(n => n[2]()).map(([k, l]) => `<a href="#/${k}" class="${k === on ? 'on' : ''}" ${k === on ? 'aria-current="page"' : ''}>${esc(l())}</a>`).join('')}<div class="foot"><a href="#/account" style="display:block;padding:0 0 6px">${esc(person(ME.full_name))}</a>${person(ME.full_name) === t('r_' + ME.role) ? '' : `<div style="color:#a9b3c2">${t('r_' + ME.role)}</div>`}<button id="lang">${isAr() ? 'English' : 'العربية'}</button> <button id="out">${t('logout')}</button></div></nav><main></main></div>`;
  $('#lang').onclick = () => { flipLang(); render(); };
  $('#out').onclick = async () => { try { await api('POST', '/api/logout'); } catch { /* already signed out */ } store.set('masar_token', null); loginView(); };
  const host = document.createElement('div');
  $('main').append(host);
  try { await view(host, ...(name === 'clients' || name === 'quotes' ? [args[0], new URLSearchParams(query)] : args.map(a => /^\d+$/.test(a) ? +a : a))); }
  catch (e) { if (mine !== seq) return; if (!(e instanceof ApiError)) throw e; if (e.status === 401) { store.set('masar_token', null); return loginView(); } host.innerHTML = `<div class="card empty">${esc(e.message)}</div>`; }
}
function loginView() {
  root().innerHTML = `<div class="login"><form><div><img src="/static/logo.png" alt=""><h1>${t('brand')}</h1><p class="mute" style="margin:4px 0 0">${t('brandSub')}</p></div>${field({ name: 'username', label: t('username'), required: 1, attrs: 'dir="ltr" autocomplete="username" autofocus' })}${field({ name: 'password', label: t('password'), type: 'password', required: 1, attrs: 'dir="ltr" autocomplete="current-password"' })}<button class="pri">${t('login')}</button><button type="button" class="link" id="lang">${isAr() ? 'English' : 'العربية'}</button></form></div>`;
  $('#lang').onclick = () => { flipLang(); loginView(); };
  $('form').onsubmit = async e => { e.preventDefault(); await act($('.pri'), async () => { store.set('masar_token', (await api('POST', '/api/login', formData(e.target))).token); await boot(); }); };
}
async function boot() {
  if (!store.get('masar_token')) return loginView();
  try { [ME, META] = await Promise.all([api('GET', '/api/me'), api('GET', '/api/meta')]); } catch (e) { if (e.status === 401) { store.set('masar_token', null); return loginView(); } root().innerHTML = `<div class="card empty">${esc(e.message)}</div>`; return; }
  await render();
}
window.addEventListener('hashchange', () => { if (ME && store.get('masar_token')) render(); });
document.addEventListener('DOMContentLoaded', boot);
