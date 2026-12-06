// MeshWatch — colonna dei nodi: dispositivi, ripetitori, terminale
import { $, el, me, state, hooks, api, post, put, del, action, ask, undoable, toast, isBusy, setBusy, menuButton, emptyState,
  fmtAgo, fmtDT, fmtTs, fmtUp, mapsUrl, dot, swatch } from './core.js';
import { map, isPhone, lastMarkers, drawRoutes, redrawTracks, refreshLegend, routeText, setShowLast, mapMode, setMapMode } from './map.js';
// ---------- vista mappa
// grafici di ripetitori e gateway: una metrica scelta (ricordata nel browser).
// I contatori (pacchetti, airtime) crescono di continuo: si mostra la differenza tra due
// letture, all'ora o in % del tempo. Dopo un riavvio del nodo ripartono da zero: quel tratto si salta.
const sum = (...v) => v.some(x => x == null) ? null : v.reduce((a, b) => a + b, 0);
export const METRICS = {
  bat: { label: 'Batteria', unit: 'V', dec: 2, get: h => h.bat_mv ? h.bat_mv / 1000 : null, pad: 0.05, color: '#30d158' },
  noise: { label: 'Rumore', unit: 'dBm', dec: 0, get: h => h.noise, pad: 1, color: '#ffd60a' },
  snr: { label: 'SNR', unit: 'dB', dec: 1, get: h => h.snr, pad: 0.5, color: '#64d2ff' },
  rssi: { label: 'RSSI', unit: 'dBm', dec: 0, get: h => h.rssi, pad: 1, color: '#bf5af2' },
  rx: { label: 'Ricevuti', unit: '/h', dec: 0, rate: 'h', get: h => h.nb_recv, pad: 1, color: '#0a84ff' },
  tx: { label: 'Inviati', unit: '/h', dec: 0, rate: 'h', get: h => h.nb_sent, pad: 1, color: '#ff9f0a' },
  flood: { label: 'Inviati flood', unit: '/h', dec: 0, rate: 'h', get: h => h.sent_flood, pad: 1, color: '#ffb340' },
  dups: { label: 'Duplicati', unit: '/h', dec: 0, rate: 'h', get: h => sum(h.flood_dups, h.direct_dups), pad: 1, color: '#ff375f' },
  air: { label: 'Airtime TX', unit: '%', dec: 2, rate: '%', get: h => h.airtime ?? h.tx_air, pad: 0.05, color: '#ff453a' },
  rxair: { label: 'Airtime RX', unit: '%', dec: 2, rate: '%', get: h => h.rx_airtime ?? h.rx_air, pad: 0.05, color: '#40c8e0' },
  errs: { label: 'Errori Rx', unit: '/h', dec: 1, rate: 'h', get: h => h.recv_errors, pad: 0.5, color: '#ac8e68' },
};
function metricPoints(history, m) {
  if (!m.rate) return history.map(h => [h.ts, m.get(h)]).filter(p => p[1] != null);
  const out = [];
  for (let i = 1; i < history.length; i++) {
    const a = history[i - 1], b = history[i], va = m.get(a), vb = m.get(b), dt = b.ts - a.ts;
    if (va == null || vb == null || dt <= 0 || vb < va) continue;            // riavvio: il contatore riparte
    if (a.uptime != null && b.uptime != null && b.uptime < a.uptime) continue;
    out.push([b.ts, m.rate === '%' ? (vb - va) / dt * 100 : (vb - va) / dt * 3600]);
  }
  return out;
}
// metriche con almeno un valore nello storico (il gateway non ha i duplicati, i firmware vecchi gli errori)
const metricsFor = history => Object.keys(METRICS).filter(k => history.some(h => METRICS[k].get(h) != null));
const metricPick = { rep: 'bat', gw: 'bat' };
try { Object.assign(metricPick, JSON.parse(localStorage.getItem('metricPick') || '{}')); } catch (e) { }
try { if (METRICS[localStorage.getItem('repMetric')] && !localStorage.getItem('metricPick')) metricPick.rep = localStorage.getItem('repMetric'); } catch (e) { }
export function metricTabs(history, scope = 'rep', onChange = render) {
  const keys = metricsFor(history);
  if (!keys.length) return null;
  if (!keys.includes(metricPick[scope])) metricPick[scope] = keys[0];
  return el('div', { className: 'metric-tabs' }, ...keys.map(k => {
    const b = el('button', { className: k === metricPick[scope] ? 'on' : '', textContent: METRICS[k].label });
    b.onclick = () => { metricPick[scope] = k; try { localStorage.setItem('metricPick', JSON.stringify(metricPick)); } catch (e) { } onChange(); };
    return b;
  }));
}
// lo stesso, come menu a tendina: nella colonna stretta della mappa 11 pulsanti sono troppi
export function metricSelect(history, scope = 'rep', onChange = render) {
  const keys = metricsFor(history);
  if (!keys.length) return null;
  if (!keys.includes(metricPick[scope])) metricPick[scope] = keys[0];
  const sel = el('select', { className: 'metric-pick' }, ...keys.map(k => el('option', { value: k, textContent: METRICS[k].label })));
  sel.value = metricPick[scope];
  sel.setAttribute('aria-label', 'Grafico da mostrare');
  sel.onchange = () => { metricPick[scope] = sel.value; try { localStorage.setItem('metricPick', JSON.stringify(metricPick)); } catch (e) { } onChange(); };
  return sel;
}
export function metricChart(history, scope = 'rep') {
  const m = METRICS[metricPick[scope]] || METRICS.bat;
  const pts = metricPoints(history, m);
  if (pts.length < 2) return el('p', { className: 'muted', style: 'margin:6px 0 0;font-size:12.5px', textContent: `${m.label}: pochi dati nel periodo` });
  const vals = pts.map(p => p[1]), lo = Math.min(...vals), hi = Math.max(...vals);
  const f = v => v.toFixed(m.dec) + (m.unit.startsWith('/') || m.unit === '%' ? '' : ' ') + m.unit;
  const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
  return el('div', {}, spark(pts, m.color, m.pad, `${m.label} ${f(lo)} – ${f(hi)}`),
    el('div', { className: 'spark-range' }, el('span', { textContent: `min ${f(lo)}` }),
      el('span', { textContent: m.rate ? `media ${f(avg)}` : `ultimo ${f(vals.at(-1))}` }), el('span', { textContent: `max ${f(hi)}` })));
}
export const num = x => x == null ? '—' : (+x).toLocaleString('it-IT');
const pair = (a, b) => `${num(a)}/${num(b)}`;
const airMin = s => s == null ? '—' : s < 60 ? s + ' s' : Math.round(s / 60) + ' min';
// tutti i contatori di un ripetitore (o del gateway, che ne ha una parte)
export function packetCells(st) {
  const out = [
    cell('Rx/Tx', pair(st.nb_recv, st.nb_sent)),
    cell('Rx flood/dir.', pair(st.recv_flood, st.recv_direct)),
    cell('Tx flood/dir.', pair(st.sent_flood, st.sent_direct)),
  ];
  if (st.flood_dups != null || st.direct_dups != null) out.push(cell('Duplicati fl./dir.', pair(st.flood_dups, st.direct_dups)));
  out.push(cell('Airtime TX/RX', `${airMin(st.airtime ?? st.tx_air)} / ${airMin(st.rx_airtime ?? st.rx_air)}`));
  if (st.tx_queue != null) out.push(cell('Coda TX', num(st.tx_queue)));
  if (st.full_evts != null) out.push(cell('Coda piena', num(st.full_evts)));
  if (st.recv_errors != null) out.push(cell('Errori Rx', num(st.recv_errors)));
  return out;
}
export function spark(pts, color, pad, label) {
  if (pts.length < 2) return null;
  const ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('class', 'spark'); svg.setAttribute('viewBox', '0 0 300 34'); svg.setAttribute('preserveAspectRatio', 'none');
  const t0 = pts[0][0], t1 = pts.at(-1)[0] || t0 + 1;
  let vmin = Math.min(...pts.map(p => p[1])), vmax = Math.max(...pts.map(p => p[1]));
  if (vmax - vmin < pad * 2) { vmin -= pad; vmax += pad; }
  const d = pts.map(([t, v], i) => `${i ? 'L' : 'M'}${((t - t0) / (t1 - t0 || 1) * 298 + 1).toFixed(1)},${(32 - (v - vmin) / (vmax - vmin) * 30).toFixed(1)}`).join('');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', d); path.setAttribute('fill', 'none'); path.setAttribute('stroke', color || '#30d158'); path.setAttribute('stroke-width', '1.6');
  path.setAttribute('vector-effect', 'non-scaling-stroke');
  const title = document.createElementNS(ns, 'title'); title.textContent = label;
  svg.append(title, path); return svg;
}
export const cell = (label, value) => el('div', {}, el('span', { textContent: label }), value);

// sensori del dispositivo (telemetria): ultimi valori e grafico del sensore scelto
const fmtSensor = (s, v) => (+v).toFixed(s.dec) + (s.unit ? ' ' + s.unit : '');
const sensorPick = {};
try { Object.assign(sensorPick, JSON.parse(localStorage.getItem('sensorPick') || '{}')); } catch (e) { }
export function sensorBlock(t) {
  const list = (t.sensors || []).filter(s => !(s.type === 'voltage' && s.channel === 1));   // la batteria è già sopra
  if (!list.length) return null;
  const dup = type => list.filter(x => x.type === type).length > 1;
  const name = s => s.label + (dup(s.type) ? ` (${s.channel})` : '');
  let cur = list.find(s => s.key === sensorPick[t.id]) || list[0];
  const box = el('div', { className: 'sensors' });
  const draw = () => {
    const pts = (t.sensor_history[cur.key] || []);
    const vals = pts.map(p => p[1]);
    const tabs = el('div', { className: 'metric-tabs' }, ...list.map(s => {
      const b = el('button', { className: s.key === cur.key ? 'on' : '', textContent: name(s) });
      b.onclick = () => { cur = s; sensorPick[t.id] = s.key; try { localStorage.setItem('sensorPick', JSON.stringify(sensorPick)); } catch (e) { } draw(); };
      return b;
    }));
    const chart = pts.length < 2 ? el('p', { className: 'muted', style: 'margin:6px 0 0;font-size:12.5px', textContent: `${name(cur)}: pochi dati nel periodo` })
      : el('div', {}, spark(pts, '#ffd60a', cur.dec ? Math.pow(10, -cur.dec) * 5 : 1, name(cur)),
        el('div', { className: 'spark-range' }, el('span', { textContent: `min ${fmtSensor(cur, Math.min(...vals))}` }),
          el('span', { textContent: `max ${fmtSensor(cur, Math.max(...vals))}` })));
    box.replaceChildren(
      el('div', { className: 'grid mono' }, ...list.map(s => cell(name(s), el('b', { textContent: fmtSensor(s, s.value), title: fmtTs(s.ts), style: 'font-weight:500' })))),
      tabs, chart);
  };
  draw();
  return box;
}

// stato del dispositivo a colpo d'occhio: aggiornato, in ritardo, non risponde, in pausa, fuori orario
function inHours(h, d = new Date()) {
  if (!h) return true;
  const [a, b] = h.split('-').map(x => { const [hh, mm] = x.split(':'); return +hh * 60 + +mm; });
  const n = d.getHours() * 60 + d.getMinutes();
  return a <= b ? n >= a && n < b : n >= a || n < b;
}
export function trackerStatus(t) {
  const age = t.last_ok ? Date.now() / 1000 - t.last_ok : null;
  const every = (t.current_interval_min || t.interval_min || 30) * 60, alert = (t.offline_alert_min || 90) * 60;
  if (t.paused) return { cls: 'pause', text: 'in pausa', tip: 'Le richieste di posizione sono sospese' };
  if (age == null) return { cls: 'ko', text: 'mai risposto', tip: 'Nessuna risposta ricevuta finora' };
  if (age <= every * 1.5 + 120) return { cls: 'ok', text: 'aggiornato', tip: `Ultima risposta ${fmtTs(t.last_ok)}` };
  if (!inHours(t.active_hours)) return { cls: 'idle', text: 'fuori orario', tip: `Fuori dalla fascia ${t.active_hours}: ultima risposta ${fmtTs(t.last_ok)}` };
  if (age <= alert) return { cls: 'warn', text: 'in ritardo', tip: `Doveva rispondere ogni ${Math.round(every / 60)} min: ultima risposta ${fmtTs(t.last_ok)}` };
  return { cls: 'ko', text: 'non risponde', tip: `Nessuna risposta da più di ${Math.round(alert / 60)} min: ultima ${fmtTs(t.last_ok)}` };
}
export const statusBadge = (t, withAge = true) => {
  const s = trackerStatus(t);
  return el('span', { className: 'stbadge ' + s.cls, title: s.tip, textContent: s.text + (withAge && t.last_ok && s.cls !== 'pause' ? ' · ' + fmtAgo(t.last_ok) : '') });
};

export function focusTracker(t) {
  const p = t.last_position; if (!p) return;
  if (isPhone()) hooks.setTab('map');
  if (mapMode !== 'trk') setMapMode('trk');
  map.setView([p.lat, p.lon], Math.max(map.getZoom(), 15));
  const m = lastMarkers[t.id]; if (m) setTimeout(() => m.openPopup(), 80);
}

function trackerCard(t) {
  const p = t.last_position;
  const meta = [];
  const bs = (t.sensors || []).find(s => s.type === 'voltage' && s.channel === 1);
  // le posizioni dagli advert non hanno la batteria: si usa l'ultima lettura del sensore
  if (bs && (!p || bs.ts >= p.ts || p.batt_v == null)) meta.push(`batteria ${bs.value.toFixed(2)} V`);
  else if (p && p.batt_v != null) meta.push(`batteria ${p.batt_v.toFixed(2)} V`);
  if (p && p.alt != null) meta.push(`quota ${Math.round(p.alt)} m`);
  if (p && p.src === 'advert') meta.push('dall\'advert');
  const rt = routeText(t.route);
  if (rt) meta.push(rt);
  if (!t.paused) meta.push((t.moving && t.current_interval_min < t.interval_min ? `in movimento, ogni ${t.current_interval_min} min` : `ogni ${t.interval_min} min`)
    + (t.active_hours ? ' (' + t.active_hours + ')' : ''));
  // la posizione è più vecchia dell'ultima risposta: il GPS non aveva il fix
  const stale = p && t.last_ok && t.last_ok - p.ts > 300;
  const admin = me && me.role === 'admin';
  const row = el('div', { className: 'row trk-acts' });
  if (me && me.role !== 'guest') {
    const key = 'poll:' + t.id;
    const poll = el('button', { className: 'primary', textContent: 'Chiedi posizione' });
    poll.onclick = () => action(poll, () => post(`/api/trackers/${t.id}/poll`),
      r => r.ok ? (r.result.lat != null ? `Posizione di ${t.label} ricevuta` : 'Risposta ricevuta, GPS senza fix') : `${t.label} non ha risposto`,
      { key, busyText: 'In attesa della radio…' });
    if (isBusy(key)) { poll.disabled = true; poll.classList.add('busy'); poll.textContent = 'In attesa della radio…'; }
    row.append(poll);
  }
  if (p) { const c = el('button', { textContent: 'Centra' }); c.onclick = () => focusTracker(t); row.append(c); }
  const items = [
    p && { label: 'Apri in Google Maps', href: mapsUrl(p.lat, p.lon) },
    admin && { label: t.paused ? 'Riprendi le richieste' : 'Metti in pausa', onClick: b => togglePause(t, b) },
    admin && { label: 'Modifica (intervallo, orari, avvisi)', onClick: () => hooks.editTracker(t) },
    admin && { label: 'Cancella traccia…', danger: true, onClick: () => clearTracks(t) },
  ].filter(Boolean);
  if (items.length) row.append(menuButton(items, `Altre azioni per ${t.label}`));
  return el('div', { className: 'trk' },
    el('div', { className: 'rep-head' }, el('span', { className: 'rep-name' }, swatch(t.color), t.label), statusBadge(t)),
    el('p', { className: 'big' }, p ? fmtDT(p.ts) : 'Nessuna posizione',
      stale ? el('small', { className: 'muted', textContent: ' · poi risposte senza fix GPS' }) : null),
    meta.length ? el('p', { className: 'muted', style: 'margin:0', textContent: meta.join(' · ') }) : null,
    sensorBlock(t), row);
}
// pausa con "Annulla": si applica subito, l'annullamento la toglie
function togglePause(t, btn) {
  const to = !t.paused;
  action(btn, () => put(`/api/trackers/${t.id}`, { paused: to })).then(r => {
    if (r) toast(to ? `${t.label} in pausa` : `${t.label}: richieste riprese`, false,
      { undo: () => action(null, () => put(`/api/trackers/${t.id}`, { paused: !to })) });
  });
}

const rangeLabel = () => { const o = $('range').selectedOptions[0], t = o ? o.textContent : ''; return /giorn/.test(t) ? `negli ultimi ${t}` : `nelle ultime ${t}`; };
let fitDone = false, lastAll = [];
// la prima volta che si vedono i dispositivi la mappa si inquadra sulle loro tracce
function fitTracks() {
  if (fitDone || !lastAll.length) return;
  lastAll.length > 1 ? map.fitBounds(lastAll, { padding: [40, 40], maxZoom: 16 }) : map.setView(lastAll[0], 15);
  fitDone = true;
}
hooks.fitTracks = fitTracks;
export const resetFit = () => { fitDone = false; };
export function render() {
  const s = state;
  $('radio').replaceChildren(dot(s.radio_connected ? 'ok' : 'ko'), el('span', { className: 'rtxt', textContent: s.radio_connected ? 'Radio collegata' : 'Radio NON collegata' }));

  // dispositivi
  const tbox = $('trackers'); tbox.replaceChildren();
  if (!s.trackers.length) tbox.append(me && me.role === 'admin'
    ? emptyState('Nessun dispositivo da seguire. Aggiungi il primo: ti serve il nome del contatto nella rubrica del gateway.', 'Aggiungi un dispositivo', () => hooks.editTracker(null))
    : emptyState('Nessun dispositivo da seguire. Li aggiunge l\'amministratore da Gestione.'));
  s.trackers.forEach(t => tbox.append(trackerCard(t)));

  // riepilogo sopra la mappa (telefono)
  $('map-summary').replaceChildren(...s.trackers.map(t => {
    const p = t.last_position, st = trackerStatus(t);
    const b = el('button', { title: st.tip }, swatch(t.color), el('span', { className: 'lbl', textContent: t.label }), el('span', { className: 'sdot ' + st.cls, ariaHidden: 'true' }),
      el('small', { textContent: p ? fmtAgo(p.ts) : 'nessuna posizione' }));
    b.setAttribute('aria-label', `${t.label}: ${st.text}, ${p ? 'posizione ' + fmtAgo(p.ts) : 'nessuna posizione'}`);
    b.onclick = () => p ? focusTracker(t) : hooks.setTab('list');
    return b;
  }));

  // l'avviso "nessuna posizione" e la legenda stanno sopra i riquadri, che possono andare su due righe
  const sumH = $('map-summary').offsetHeight;   // 0 con la mappa nascosta: resta il valore di prima
  if (sumH) $('mapwrap').style.setProperty('--sum-h', sumH + 'px');
  // tracce
  setShowLast(!(s.range && s.range.until));
  $('map-empty').dataset.range = JSON.stringify(s.range || null);
  $('map-empty-text').textContent = s.range && s.range.until ? 'Nessuna posizione nel periodo scelto.' : `Nessuna posizione ${rangeLabel()}.`;
  const all = redrawTracks(s.trackers);
  drawRoutes(s.range && s.range.until ? [] : s.trackers);
  refreshLegend();
  lastAll = all;
  if (mapMode === 'trk') fitTracks();   // con la rete sullo schermo vale l'inquadratura della rete
  // ripetitori
  const box = $('reps'); box.replaceChildren();
  if (!s.repeaters.length) box.append(me && me.role === 'admin'
    ? emptyState('Nessun ripetitore monitorato. Aggiungine uno per vedere batteria, segnale e traffico.', 'Aggiungi un ripetitore', () => hooks.editRepeater(null))
    : emptyState('Nessun ripetitore monitorato.'));
  s.repeaters.forEach(r => box.append(repCard(r)));
  // riepilogo nel titolo: serve con più nodi o quando qualcosa non va (con uno solo che sta bene lo dice già la sua scheda)
  const down = s.repeaters.filter(r => !r.last_ok && r.last_poll).length, nr = s.repeaters.length;
  $('reps-sum').replaceChildren(down ? el('span', { className: 'bad', textContent: nr === 1 ? 'non risponde' : `${down} su ${nr} non rispond${down === 1 ? 'e' : 'ono'}` })
    : nr > 1 ? el('span', { className: 'good', textContent: `tutti e ${nr} rispondono` }) : '');
  const late = s.trackers.filter(t => ['ko', 'warn'].includes(trackerStatus(t).cls)).length, nt = s.trackers.length;
  $('trk-sum').replaceChildren(late ? el('span', { className: 'bad', textContent: nt === 1 ? 'in ritardo' : `${late} su ${nt} in ritardo` })
    : nt > 1 ? el('span', { className: 'good', textContent: `${nt} aggiornati` }) : '');

  $('contacts-n').textContent = s.contacts.length ? String(s.contacts.length) : '';
  $('contacts').replaceChildren(...(s.contacts.length ? s.contacts.map(c => el('span', { className: 'ctc-chip', title: c.type }, c.name, el('small', { textContent: c.type })))
    : [el('span', { className: 'muted', textContent: 'nessuno: compaiono quando il gateway sente i loro advert' })]));
  fillTermNodes();
}

// scheda del ripetitore: prima i quattro valori che dicono se sta bene, poi il grafico,
// i contatori del traffico in una parte richiudibile (aperta o chiusa resta com'era)
let repMore = false;
try { repMore = localStorage.getItem('repMore') === '1'; } catch (e) { }
function repCard(r) {
  const st = r.status, ok = !!r.last_ok;
  const item = el('div', { className: 'rep' },
    el('div', { className: 'rep-head' },
      el('span', { className: 'rep-name' }, dot(ok ? 'ok' : r.last_poll ? 'ko' : ''), r.name),
      el('span', { className: 'muted', title: st ? fmtTs(st.ts) : '', textContent: st ? fmtAgo(st.ts) : 'nessun dato' })));
  if (!ok && r.last_poll) item.append(el('p', { className: 'rep-warn', textContent: 'Non ha risposto all\'ultima richiesta' + (st ? ': i valori sono dell\'ultima risposta.' : '.') }));
  if (!st) return item;
  const kv = (label, value, unit) => el('div', { title: `${label}: ${value}${unit ? ' ' + unit : ''}` }, el('span', { textContent: label }),
    el('span', { className: 'v' }, el('b', { textContent: value }), unit ? el('small', { textContent: ' ' + unit }) : ''));
  item.append(el('div', { className: 'rep-kv' },
    kv('Batteria', st.bat_mv ? (st.bat_mv / 1000).toFixed(2) : '—', st.bat_mv ? 'V' : ''),
    kv('SNR', st.snr != null ? (+st.snr).toFixed(1) : '—', st.snr != null ? 'dB' : ''),
    kv('Rumore', st.noise ?? '—', st.noise != null ? 'dBm' : ''),
    kv('Acceso da', fmtUp(st.uptime))));
  const pick = metricSelect(r.history, 'rep');
  if (pick) item.append(el('div', { className: 'rep-chart' }, el('div', { className: 'rep-chart-h' }, el('span', { textContent: 'Grafico' }), pick), metricChart(r.history, 'rep')));
  const sum = el('summary', { textContent: 'Traffico e contatori' });
  const more = el('details', { className: 'rep-more' }, sum,
    el('div', { className: 'grid mono' }, cell('RSSI', (st.rssi ?? '—') + ' dBm'), ...packetCells(st)));
  more.open = repMore;
  // si ricorda subito al clic (anche Invio e spazio): l'evento "toggle" arriva dopo, e se nel frattempo
  // la colonna si ridisegna la scheda nuova nascerebbe chiusa
  sum.onclick = () => { repMore = !more.open; try { localStorage.setItem('repMore', repMore ? '1' : '0'); } catch (e) { } };
  item.append(more);
  return item;
}

// cancella la traccia (di un dispositivo o di tutti): dalla mappa sparisce tutto.
// Parte dopo qualche secondo: fino ad allora "Annulla" la rimette com'era.
export async function clearTracks(t) {
  const who = t ? `di ${t.label}` : 'di tutti i dispositivi';
  if (!await ask({ title: `Cancellare la traccia ${who}?`, text: 'Tutte le posizioni, compresa l\'ultima, vengono eliminate. Hai qualche secondo per annullare.',
    target: t ? t.label : state.trackers.map(x => x.label).join(', '), ok: 'Cancella traccia', danger: true })) return;
  const hide = state.trackers.filter(x => !t || x.id === t.id).map(x => x.id);
  redrawTracks(state.trackers.map(x => hide.includes(x.id) ? { ...x, track: [], last_position: null } : x));
  const r = await undoable(`Traccia ${who} cancellata`, keep => del(t ? `/api/trackers/${t.id}/track` : '/api/track', keep),
    { onUndo: () => redrawTracks(state.trackers) });
  if (r) { toast(r.deleted ? `Eliminati ${r.deleted} punti` : 'Nessun punto da cancellare'); fitDone = false; hooks.refresh(); }
}
hooks.clearTracks = clearTracks;

$('btn-reps').onclick = e => action(e.target, () => post('/api/repeaters/poll'), 'Ripetitori interrogati', { busyText: 'Interrogo i ripetitori…' });
$('btn-advert').onclick = e => action(e.target, () => post('/api/advert'), 'Advert inviato');

// ---------- terminale
const DANGER = ['reboot', 'set ', 'password', 'erase', 'start ota', 'clear', 'setperm', 'gps sync', 'time ', 'clock sync', 'region '];
const isDanger = c => { c = c.trim().toLowerCase(); return DANGER.some(p => c === p.trim() || c.startsWith(p)); };
const hist = []; let histPos = 0, termBusy = false;
function termLine(text, cls, ts) {
  const out = $('term-out'), line = el('div');
  if (ts) line.append(el('span', { className: 'ts', textContent: new Date(ts * 1000).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' }) + ' ' }));
  line.append(el('span', { className: cls || '', textContent: text }));
  out.append(line); out.scrollTop = out.scrollHeight;
}
export function fillTermNodes() {
  if (!me || me.role !== 'admin') return;
  const sel = $('term-node'), names = state.repeaters.map(r => r.name);
  const cur = [...sel.options].map(o => o.value);
  if (names.join('|') === cur.join('|')) return;
  const keep = sel.value; sel.replaceChildren(...names.map(n => el('option', { value: n, textContent: n })));
  if (names.includes(keep)) sel.value = keep; else loadTermHistory();
}
async function loadTermHistory() {
  $('term-out').replaceChildren();
  if (!$('term-node').value) return termLine('Nessun ripetitore configurato.', 'ts');
  try {
    const rows = await api('/api/cli/' + encodeURIComponent($('term-node').value));
    rows.forEach(r => { termLine('> ' + r.cmd, 'cmd', r.ts); termLine(r.reply ?? '(nessuna risposta)', r.reply == null ? 'err' : ''); });
    if (!rows.length) termLine('Nessun comando inviato a questo ripetitore.', 'ts');
  } catch (e) { }
}
async function sendCmd(cmd) {
  cmd = cmd.trim(); const node = $('term-node').value;
  if (!cmd || !node || termBusy) return;
  let confirm = false;
  if (isDanger(cmd)) {
    if (!await ask({ title: `Inviare il comando a ${node}?`, text: 'È un comando che modifica o riavvia il ripetitore.', target: cmd, ok: 'Invia', danger: true })) return;
    confirm = true;
  }
  termBusy = true; setBusy($('term-send'), true);
  hist.push(cmd); histPos = hist.length; $('term-cmd').value = '';
  termLine('> ' + cmd, 'cmd', Date.now() / 1000);
  const wait = el('div', { className: 'ts', textContent: '… in attesa della risposta via radio' }); $('term-out').append(wait);
  try {
    const r = await post('/api/cli', { node, cmd, confirm });
    wait.remove(); termLine(r.ok ? r.reply : '(nessuna risposta: ripetitore non raggiungibile o password errata)', r.ok ? '' : 'err');
  } catch (e) { wait.remove(); if (e.message !== 'login') termLine('Errore: ' + e.message, 'err'); }
  termBusy = false; setBusy($('term-send'), false); $('term-cmd').focus();
}
$('term-form').onsubmit = e => { e.preventDefault(); sendCmd($('term-cmd').value); };
$('term-node').onchange = loadTermHistory;
document.querySelectorAll('.chips button').forEach(b => b.onclick = () => sendCmd(b.dataset.c));
$('term-cmd').onkeydown = e => {
  if (e.key === 'ArrowUp' && histPos > 0) { histPos--; $('term-cmd').value = hist[histPos]; e.preventDefault(); }
  if (e.key === 'ArrowDown') { histPos = Math.min(hist.length, histPos + 1); $('term-cmd').value = hist[histPos] ?? ''; e.preventDefault(); }
};
