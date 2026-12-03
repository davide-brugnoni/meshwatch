// MeshWatch — avvio della pagina: schede, periodo, aggiornamento e tempo reale.
// È il modulo d'ingresso (unico <script type="module"> della pagina): importa gli altri
// e collega con `hooks` le funzioni che i moduli più in basso chiamano verso l'alto.
import { $, me, setMe, setState, state, live, setLiveFlag, hooks, api, toast, showLogin } from './core.js';
import { map, isPhone, layersCtl, netLayer, covLayer, routeLayer, loadNetwork, loadCoverage, useTileCache } from './map.js';
import { render, resetFit } from './nodes.js';
import { chatPollSoon, loadChat, setUnread } from './chat.js';
import * as admin from './admin.js';
import { loadStats, statsSoon, loadNodeAlerts } from './stats.js';
import { loadPublish } from './publish.js';

// ---------- schede
// 'map' e 'list' su computer sono la stessa vista (mappa + colonna); sul telefono sono separate
const HASH = { admin: '#gestione', list: '#nodi', chat: '#chat', stats: '#statistiche', map: '#' };
function setTab(t) {
  if (t === 'admin' && (!me || me.role !== 'admin')) { showLogin(); return; }
  if ((t === 'chat' || t === 'stats') && (!me || !['admin', 'viewer'].includes(me.role))) { showLogin(); return; }
  history.replaceState(null, '', HASH[t] || '#');
  ['admin', 'list', 'chat', 'stats'].forEach(k => document.body.classList.toggle('tab-' + k, t === k));
  const head = { map: t === 'map' || t === 'list', chat: t === 'chat', stats: t === 'stats', admin: t === 'admin' };
  Object.entries(head).forEach(([k, on]) => { const b = $('tab-' + k); b.classList.toggle('on', on); b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
  document.querySelectorAll('#mnav button').forEach(b => {
    const on = b.dataset.t === t; b.classList.toggle('on', on);
    if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
  if (t === 'admin') {
    admin.loadAdmin(); admin.loadGateway(); admin.loadFirmware(); admin.loadFirmwareSchedule(); admin.loadSystem(); admin.loadUpdate();
    admin.loadMaintenance(); admin.loadBatteryAlerts(); admin.loadTileCache(); admin.loadContacts(); admin.loadReport(); admin.loadRestore();
    loadNodeAlerts(); loadPublish(); admin.loadSolar(); admin.loadClean(); admin.loadAlertCharts();
  }
  else if (t === 'chat') loadChat();
  else if (t === 'stats') loadStats();
  else setTimeout(() => map.invalidateSize(), 50);
  chatPollSoon();
}
['map', 'chat', 'admin', 'stats'].forEach(k => { $('tab-' + k).onclick = () => setTab(k); });
// schede in alto: frecce sinistra/destra come in un normale gruppo di schede
$('tabs').addEventListener('keydown', e => {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
  const tabs = [...$('tabs').querySelectorAll('[role=tab]')].filter(b => b.offsetParent);
  const i = tabs.indexOf(document.activeElement); if (i < 0) return;
  const j = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : (i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
  e.preventDefault(); tabs[j].focus(); tabs[j].click();
});
document.querySelectorAll('#mnav button').forEach(b => b.onclick = () => setTab(b.dataset.t));

// ---------- periodo della mappa: ore fisse o intervallo personalizzato (dal … al …, al massimo 31 giorni)
let custom = null;   // { since, until } in secondi
try { custom = JSON.parse(localStorage.getItem('customRange') || 'null'); } catch (e) { }
const toLocalInput = ts => { const d = new Date(ts * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
const shortDT = ts => new Date(ts * 1000).toLocaleString('it-IT', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
function rangeQuery() {
  if ($('range').value === 'custom' && custom) return `hours=${Math.max(1, Math.ceil((custom.until - custom.since) / 3600))}&until=${custom.until}`;
  return 'hours=' + ($('range').value === 'custom' ? 24 : $('range').value);
}
function showCustomLabel() {
  const o = $('range').querySelector('option[value=custom]');
  o.textContent = custom ? `${shortDT(custom.since)} → ${shortDT(custom.until)}` : 'Personalizzato…';
}
let prevRange = $('range').value;
$('range').onchange = () => {
  if ($('range').value === 'custom') { openCustom(); return; }
  prevRange = $('range').value;
  try { localStorage.setItem('range', prevRange); } catch (e) { }
  resetFit(); refresh();
};
function openCustom() {
  const now = Math.floor(Date.now() / 1000), f = $('form-range');
  f.from.value = toLocalInput(custom ? custom.since : now - 7 * 86400);
  f.to.value = toLocalInput(custom ? custom.until : now);
  f.to.max = toLocalInput(now);
  $('range-err').textContent = '';
  $('dlg-range').showModal();
  f.from.focus();
}
$('form-range').onsubmit = e => {
  const f = e.target;
  if (e.submitter && e.submitter.value === 'cancel') { $('range').value = prevRange; return; }
  const since = Math.floor(new Date(f.from.value).getTime() / 1000), until = Math.min(Math.floor(new Date(f.to.value).getTime() / 1000), Math.floor(Date.now() / 1000));
  const err = !since || !until ? 'Scegli inizio e fine' : until <= since ? 'La fine deve venire dopo l\'inizio' : until - since > 31 * 86400 ? 'Al massimo 31 giorni' : '';
  if (err) { e.preventDefault(); $('range-err').textContent = err; return; }
  custom = { since, until };
  try { localStorage.setItem('customRange', JSON.stringify(custom)); localStorage.setItem('range', 'custom'); } catch (x) { }
  prevRange = 'custom'; showCustomLabel(); resetFit(); refresh();
};
$('dlg-range').addEventListener('cancel', () => { $('range').value = prevRange; });
hooks.setRange = h => { $('range').value = String(h); $('range').onchange(); };
$('map-empty-btn').onclick = () => {
  const opts = [...$('range').options].map(o => o.value).filter(v => v !== 'custom').map(Number);
  const cur = $('range').value === 'custom' ? 0 : +$('range').value, next = opts.find(v => v > cur);
  if (next) hooks.setRange(next); else openCustom();
};

// ---------- aggiornamento
let lastRefresh = 0;
async function refresh() {
  // chi sta scrivendo nella colonna (es. il terminale) non deve vedersi cancellare il campo
  const a = document.activeElement;
  if (a && a.tagName === 'INPUT' && ($('trackers').contains(a) || $('reps').contains(a))) { setTimeout(refresh, 5000); return; }
  lastRefresh = Date.now();
  let fresh = null;
  try { fresh = await api('/api/state?' + rangeQuery()); } catch (e) { }   // rete o login: riprova al prossimo giro
  if (fresh) { setState(fresh); render(); }   // un errore nel disegno deve vedersi in console, non sparire
  if (state && state.unread != null) setUnread(state.unread);
  loadNetwork();
  loadCoverage();
}
hooks.refresh = refresh;
hooks.loadAdmin = admin.loadAdmin;
hooks.setTab = setTab;

async function init() {
  try { setMe(await api('/api/me')); } catch (e) { return; }
  if (!me.role) { showLogin(); return; }   // mappa non libera: serve il login
  useTileCache(me.tile_cache !== false);
  const guest = me.role === 'guest';
  document.body.classList.toggle('admin', me.role === 'admin');
  document.body.classList.toggle('guest', guest);
  $('logout').style.display = guest ? 'none' : '';
  $('login-btn').style.display = guest ? '' : 'none';
  $('login-btn').textContent = me.setup ? 'Imposta password' : 'Accedi';
  $('whoami').textContent = guest ? '' : me.username;
  let r = null; try { r = localStorage.getItem('range'); } catch (e) { }
  if (r && [...$('range').options].some(o => o.value === r) && (r !== 'custom' || custom)) $('range').value = r;
  prevRange = $('range').value; showCustomLabel();
  if (!guest) {
    const saved = (k, def) => { try { const v = localStorage.getItem(k); return v == null ? def : v === '1'; } catch (e) { return def; } };
    layersCtl.addOverlay(netLayer, 'Rete MeshCore'); if (saved('netLayer', false)) netLayer.addTo(map);
    layersCtl.addOverlay(covLayer, 'Copertura'); if (saved('covLayer', false)) covLayer.addTo(map);
    layersCtl.addOverlay(routeLayer, 'Percorsi'); if (saved('routeLayer', true)) routeLayer.addTo(map);
  }
  await refresh();
  if (me.role === 'admin' && location.hash === '#gestione') setTab('admin');
  else if (location.hash === '#chat' && !guest) setTab('chat');
  else if (location.hash === '#statistiche' && !guest) setTab('stats');
  else if (location.hash === '#nodi' && isPhone()) setTab('list');
  else setTab('map');
  chatPollSoon();
  connectEvents();
  // controllo periodico di riserva: ogni minuto senza tempo reale, ogni 5 minuti con
  setInterval(() => { if (!live || Date.now() - lastRefresh > 300000) refresh(); }, 60000);
  if (me.role === 'admin') admin.updateBadge();
  // sul telefono, quando si torna alla pagina (app in primo piano), aggiorna subito
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return;
    refresh(); chatPollSoon();
    if (!events || events.readyState === EventSource.CLOSED) connectEvents();
  });
}

// ---------- tempo reale: il Raspberry avvisa quando cambia qualcosa (Server-Sent Events)
let events = null, stateTimer = null;
function setLive(on) {
  setLiveFlag(on);
  $('radio').title = on ? 'Aggiornamento in tempo reale attivo' : 'Aggiornamento ogni minuto (tempo reale non disponibile)';
  $('radio').classList.toggle('live', on);
  if (!on && document.body.classList.contains('tab-stats')) $('st-reload').hidden = false;
}
function connectEvents() {
  if (!window.EventSource) return;
  if (events) events.close();
  events = new EventSource('/api/events');
  events.addEventListener('hello', () => { if (!live && lastRefresh && Date.now() - lastRefresh > 5000) refresh(); setLive(true); });
  // più notizie ravvicinate (es. il giro dei ripetitori) = un solo aggiornamento
  events.addEventListener('state', () => { clearTimeout(stateTimer); stateTimer = setTimeout(refresh, 800); });
  events.addEventListener('chat', () => chatPollSoon());
  events.addEventListener('state', () => statsSoon());
  events.addEventListener('firmware', () => { if (document.body.classList.contains('tab-admin')) { admin.loadFirmware(); admin.loadGateway(); } });
  events.onerror = () => setLive(false);   // il browser riprova da solo (es. dopo un riavvio)
}
// errori imprevisti: si vedono in console e, una volta, anche nella pagina
let shown = false;
addEventListener('unhandledrejection', e => {
  if (shown || (e.reason && e.reason.message === 'login')) return;
  shown = true; toast('Qualcosa non ha funzionato: ricarica la pagina se resta bloccata', true);
});
init();
