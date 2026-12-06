// MeshWatch — modulo di base: utilità, chiamate all'API, notifiche, conferme e login.
// Non importa nessun altro modulo della pagina: chi sta "sopra" (schede, aggiornamento)
// si aggancia da main.js tramite `hooks`, così non ci sono dipendenze circolari.
export const $ = id => document.getElementById(id);
export const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag); Object.assign(e, props); e.append(...kids.filter(k => k != null)); return e; };

// stato condiviso: lo cambia solo questo modulo (con i setter), gli altri lo leggono sempre aggiornato
export let me = null, state = null, adm = null, live = false;
export const setMe = v => { me = v; };
// i dispositivi aggiunti prima del tema attuale hanno i colori di allora: si mostrano con quelli nuovi
const OLD_COLORS = { '#2fb38a': '#30d158', '#ff7a45': '#ff9f0a', '#5aa9ff': '#64d2ff', '#e8c547': '#ffd60a', '#c77dff': '#bf5af2', '#ff5c8a': '#ff375f' };
export const tint = c => OLD_COLORS[(c || '').toLowerCase()] || c;
export const setState = v => { if (v && v.trackers) v.trackers.forEach(t => { t.color = tint(t.color); }); state = v; };
export const setAdm = v => { adm = v; };
export const setLiveFlag = v => { live = v; };
// funzioni dei moduli "sopra", impostate da main.js
export const hooks = { refresh: async () => { }, loadAdmin: async () => { }, setTab: () => { } };

// ---------- formati
export function fmtAgo(ts) {
  const min = Math.round((Date.now() / 1000 - ts) / 60);
  return min < 1 ? 'adesso' : min < 120 ? `${min} min fa` : min < 2880 ? `${Math.round(min / 60)} ore fa` : `${Math.round(min / 1440)} giorni fa`;
}
export function fmtDT(ts) {
  const d = new Date(ts * 1000);
  return `${d.toLocaleDateString('it-IT', { day: '2-digit', month: '2-digit' })} ${d.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' })}`;
}
export function fmtTs(ts) { return ts ? `${fmtDT(ts)} · ${fmtAgo(ts)}` : 'mai'; }
export function fmtUp(s) { if (!s) return '—'; const d = Math.floor(s / 86400); return `${d}g ${Math.floor((s % 86400) / 3600)}h`; }
export const mapsUrl = (lat, lon) => `https://www.google.com/maps?q=${lat.toFixed(6)},${lon.toFixed(6)}`;
export const dot = cls => el('span', { className: 'dot ' + (cls || ''), ariaHidden: 'true' });
export const swatch = c => { const s = el('span', { className: 'swatch', ariaHidden: 'true' }); s.style.background = tint(c); return s; };

// ---------- notifiche in basso: le conferme spariscono da sole, gli errori restano finché non si chiudono
const MAX_TOASTS = 3;
export function toast(msg, err, opts = {}) {
  const box = $('toast');
  const t = el('div', { className: 'toast' + (err ? ' err' : ''), role: err ? 'alert' : 'status' }, el('span', { className: 'tmsg', textContent: msg }));
  let timer = null;
  const close = () => { clearTimeout(timer); t.remove(); };
  if (opts.undo) {
    const b = el('button', { className: 'undo', textContent: 'Annulla' });
    b.onclick = () => { close(); opts.undo(); };
    t.append(b);
  }
  if (err || opts.sticky) {
    const x = el('button', { className: 'x', textContent: '×', title: 'Chiudi', ariaLabel: 'Chiudi l\'avviso' });
    x.onclick = close;
    t.append(x);
  }
  if (!err && !opts.sticky) timer = setTimeout(close, opts.ms || 4000);
  box.append(t);
  while (box.children.length > MAX_TOASTS) box.firstChild.remove();
  return close;
}
export function clearToasts() { $('toast').replaceChildren(); }

// Azione rimandata di qualche secondo con "Annulla" (es. cancellare una traccia).
// run(keepalive) fa la richiesta; se la pagina si chiude prima, parte subito.
const pending = new Set();
export function undoable(msg, run, { onUndo, ms = 6000 } = {}) {
  return new Promise(resolve => {
    const job = { done: false };
    const go = keep => {
      if (job.done) return; job.done = true; pending.delete(job); clearTimeout(job.timer); closeT();
      Promise.resolve(run(keep)).then(resolve, e => { if (e.message !== 'login') toast('Errore: ' + e.message, true); resolve(null); });
    };
    const closeT = toast(msg, false, { ms, undo: () => {
      if (job.done) return; job.done = true; pending.delete(job); clearTimeout(job.timer);
      if (onUndo) onUndo();
      resolve(null);
    } });
    job.go = go; job.timer = setTimeout(() => go(false), ms);
    pending.add(job);
  });
}
addEventListener('pagehide', () => pending.forEach(j => j.go(true)));

// ---------- conferma in stile con la pagina (al posto di confirm())
// ask({ title, text, target, ok, danger }) → true / false
export function ask({ title, text = '', target = '', ok = 'Conferma', cancel = 'Annulla', danger = false }) {
  const d = $('dlg');
  $('dlg-title').textContent = title;
  $('dlg-text').textContent = text;
  $('dlg-target').textContent = target;
  $('dlg-target').hidden = !target;
  const okB = $('dlg-ok'), noB = $('dlg-cancel');
  okB.textContent = ok; noB.textContent = cancel;
  okB.className = danger ? 'danger-fill' : 'primary';
  d.classList.toggle('danger', danger);
  d.returnValue = '';
  return new Promise(resolve => {
    d.addEventListener('close', () => resolve(d.returnValue === 'ok'), { once: true });
    if (typeof d.showModal === 'function') d.showModal(); else d.setAttribute('open', '');
    // per le azioni pericolose il tasto Invio non deve confermare: il fuoco parte da Annulla
    (danger ? noB : okB).focus();
  });
}
$('dlg').addEventListener('click', e => { if (e.target === $('dlg')) $('dlg').close('cancel'); });   // clic fuori = annulla

// ---------- API
export async function api(path, opts = {}) {
  const r = await fetch(path, { credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, ...opts });
  if (r.status === 401) { showLogin(); throw new Error('login'); }
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    const d = Array.isArray(j.detail) ? 'valori non validi' : j.detail;
    throw new Error(d || r.statusText);
  }
  return r.json();
}
export const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b || {}) });
export const put = (p, b) => api(p, { method: 'PUT', body: JSON.stringify(b || {}) });
export const del = (p, keepalive = false) => api(p, { method: 'DELETE', keepalive });

// Pulsante occupato: disattivato, con la rotellina e (facoltativo) un testo d'attesa.
// key: le operazioni in corso restano note anche se la scheda viene ridisegnata (es. "Chiedi posizione").
const busyKeys = new Set();
export const isBusy = key => busyKeys.has(key);
export function setBusy(btn, on, text) {
  if (!btn) return;
  btn.disabled = on;
  btn.classList.toggle('busy', on);
  if (on) { btn.setAttribute('aria-busy', 'true'); if (text) { btn._label = btn.textContent; btn.textContent = text; } }
  else { btn.removeAttribute('aria-busy'); if (btn._label != null) { btn.textContent = btn._label; btn._label = null; } }
}
export async function action(btn, fn, okMsg, opts = {}) {
  if (opts.key) { if (busyKeys.has(opts.key)) return; busyKeys.add(opts.key); }
  setBusy(btn, true, opts.busyText);
  try {
    const r = await fn();
    if (okMsg) toast(typeof okMsg === 'function' ? okMsg(r) : okMsg);
    if (opts.key) busyKeys.delete(opts.key);
    await hooks.refresh(); if (adm) await hooks.loadAdmin();
    return r;
  }
  catch (e) { if (e.message !== 'login') toast('Errore: ' + e.message, true); }
  finally { if (opts.key) busyKeys.delete(opts.key); setBusy(btn, false); }
}

// ---------- login
// la mappa può essere libera: in quel caso il login si può chiudere
export function showLogin() {
  const setup = !!(me && me.setup), canClose = !!(me && me.role);
  $('login-form').hidden = setup; $('setup-form').hidden = !setup;
  $('login-msg').hidden = !canClose;
  document.querySelectorAll('.login-cancel').forEach(b => b.hidden = !canClose);
  $('login').style.display = 'flex';
  const f = setup ? $('setup-form') : $('login-form');
  setTimeout(() => f.querySelector(setup ? 'input[type=password]' : 'input').focus(), 50);
}
function hideLogin() { $('login').style.display = 'none'; if (document.body.classList.contains('tab-admin')) hooks.setTab('map'); }
document.querySelectorAll('.login-cancel').forEach(b => b.onclick = hideLogin);
$('login').addEventListener('keydown', e => { if (e.key === 'Escape' && me && me.role) hideLogin(); });
$('login-btn').onclick = showLogin;
$('setup-form').onsubmit = async e => {
  e.preventDefault();
  const f = e.target, err = $('setup-err');
  if (f.password.value !== f.password2.value) { err.textContent = 'Le due password non coincidono'; return; }
  const r = await fetch('/api/setup', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: f.username.value.trim(), password: f.password.value }) });
  if (!r.ok) { const j = await r.json().catch(() => ({})); err.textContent = Array.isArray(j.detail) ? 'Utente (2-32 lettere/numeri) o password (min 8) non validi' : (j.detail || 'Errore'); return; }
  location.hash = '#gestione'; location.reload();
};
$('login-form').onsubmit = async e => {
  e.preventDefault();
  const f = new FormData(e.target), btn = e.target.querySelector('.primary');
  setBusy(btn, true);
  const r = await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: f.get('username'), password: f.get('password') }) }).catch(() => null);
  setBusy(btn, false);
  if (!r) { $('login-err').textContent = 'Raspberry non raggiungibile'; return; }
  if (!r.ok) { const j = await r.json().catch(() => ({})); $('login-err').textContent = r.status === 429 ? j.detail : 'Credenziali errate'; return; }
  location.reload();
};
$('logout').onclick = async () => { await fetch('/api/logout', { method: 'POST' }); location.reload(); };

// ---------- menu a comparsa "⋯" (azioni secondarie di una scheda)
// items: [{ label, onClick, href, danger }]; le voci nulle vengono saltate
let openMenu = null;
export function closeMenu() { if (openMenu) { openMenu.btn.setAttribute('aria-expanded', 'false'); openMenu.box.remove(); openMenu = null; } }
export function menuButton(items, label = 'Altre azioni') {
  const btn = el('button', { className: 'more', textContent: '⋯', title: label, ariaLabel: label });
  btn.setAttribute('aria-haspopup', 'menu'); btn.setAttribute('aria-expanded', 'false');
  btn.onclick = e => {
    e.stopPropagation();
    if (openMenu && openMenu.btn === btn) { closeMenu(); return; }
    closeMenu();
    const box = el('div', { className: 'menu', role: 'menu' }, ...items.filter(Boolean).map(it => {
      const a = it.href ? el('a', { href: it.href, target: '_blank', rel: 'noopener', textContent: it.label })
        : el('button', { textContent: it.label });
      a.setAttribute('role', 'menuitem');
      if (it.danger) a.classList.add('danger');
      a.onclick = ev => { closeMenu(); if (it.onClick) { ev.preventDefault(); it.onClick(btn); } };
      return a;
    }));
    document.body.append(box);
    const r = btn.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.right - w)) + 'px';
    box.style.top = (r.bottom + h + 8 > innerHeight ? Math.max(8, r.top - h - 4) : r.bottom + 4) + 'px';
    btn.setAttribute('aria-expanded', 'true');
    openMenu = { btn, box };
    box.querySelector('[role=menuitem]').focus();
  };
  return btn;
}
document.addEventListener('click', e => { if (openMenu && !openMenu.box.contains(e.target)) closeMenu(); });
document.addEventListener('keydown', e => {
  if (!openMenu) return;
  const items = [...openMenu.box.querySelectorAll('[role=menuitem]')], i = items.indexOf(document.activeElement);
  if (e.key === 'Escape') { const b = openMenu.btn; closeMenu(); b.focus(); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
});
addEventListener('scroll', closeMenu, true);
addEventListener('resize', closeMenu);

// stato vuoto con invito all'azione: testo e, se serve, un pulsante
export function emptyState(text, btnLabel, onClick) {
  const box = el('div', { className: 'empty' }, el('p', { textContent: text }));
  if (btnLabel) { const b = el('button', { className: 'primary', textContent: btnLabel }); b.onclick = onClick; box.append(b); }
  return box;
}
