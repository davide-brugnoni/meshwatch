// MeshWatch — mappa: mappe di base, tracce con popup, percorsi, rete, copertura, legenda e riproduzione
import { $, el, me, hooks, api, fmtAgo, fmtTs, mapsUrl } from './core.js';

/* global L */
export const map = L.map('map').setView([42.5, 12.5], 6);
export const isPhone = () => matchMedia('(max-width: 820px)').matches;
// mappe di base, tutte gratuite e senza chiave; la scelta resta salvata nel browser
const OSM = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
const esriImg = () => L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 19, attribution: '© Esri, Maxar, Earthstar Geographics' });
// OpenStreetMap, CyclOSM e OpenTopoMap possono passare dalla cache del Raspberry (Gestione → Cache delle mappe):
// le zone già viste arrivano dalla SD, senza aspettare Internet
const CACHED = {
  osm: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  cyclosm: 'https://{s}.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png',
  topo: 'https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png',
};
let tileCache = true;
try { tileCache = localStorage.getItem('tileCache') !== '0'; } catch (e) { }
const tileUrl = k => tileCache ? `/api/tiles/${k}/{z}/{x}/{y}` : CACHED[k];
const cachedLayers = {};
const cachedLayer = (k, opts) => (cachedLayers[k] = L.tileLayer(tileUrl(k), opts));
export function useTileCache(on) {
  try { localStorage.setItem('tileCache', on ? '1' : '0'); } catch (e) { }
  if (on === tileCache) return;
  tileCache = on;
  Object.entries(cachedLayers).forEach(([k, l]) => l.setUrl(tileUrl(k)));
}
const BASES = {
  'OpenStreetMap': cachedLayer('osm', { maxZoom: 19, attribution: OSM, referrerPolicy: 'origin' }),
  'Escursionismo (CyclOSM)': cachedLayer('cyclosm', { maxZoom: 20, attribution: OSM + ' · CyclOSM', referrerPolicy: 'origin' }),
  'Topografica (OpenTopoMap)': cachedLayer('topo', { maxZoom: 17, attribution: OSM + ' · © OpenTopoMap (CC-BY-SA)' }),
  'Satellite (Esri)': esriImg(),
  'Satellite con nomi': L.layerGroup([esriImg(), L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', { maxZoom: 19 })]),
};
let baseName = 'OpenStreetMap';
try { if (BASES[localStorage.getItem('baseLayer')]) baseName = localStorage.getItem('baseLayer'); } catch (e) { }
BASES[baseName].addTo(map);
// linee e punti su canvas: un solo disegno invece di centinaia di elementi SVG (più leggero sul telefono);
// la tolleranza allarga la zona che si può toccare attorno alle linee sottili
const canvas = L.canvas({ padding: .5, tolerance: matchMedia('(pointer: coarse)').matches ? 10 : 4 });
export const trackLayer = L.layerGroup().addTo(map);
export const netLayer = L.layerGroup();     // mappa della rete MeshCore (solo con login)
export const routeLayer = L.layerGroup();   // percorso dell'ultima risposta (solo con login)
export const covLayer = L.layerGroup();     // copertura (solo con login)
export const layersCtl = L.control.layers(BASES, {}).addTo(map);
// i test del browser contano linee e punti da qui: sul canvas non sono elementi della pagina
map.getContainer()._mw = { map, trackLayer, netLayer, routeLayer, covLayer };
map.on('baselayerchange', e => { try { localStorage.setItem('baseLayer', e.name); } catch (err) { } });
// livelli facoltativi: la scelta resta nel browser
const SAVED = [[covLayer, 'covLayer'], [routeLayer, 'routeLayer']];
map.on('overlayadd', e => {
  const s = SAVED.find(x => x[0] === e.layer); if (s) try { localStorage.setItem(s[1], '1'); } catch (err) { }
  if (e.layer === netLayer) loadNetwork(true);
  if (e.layer === covLayer) { covLegend.setPosition(isPhone() ? 'topleft' : 'bottomleft').addTo(map); loadCoverage(); }
  refreshLegend();
});
map.on('overlayremove', e => {
  const s = SAVED.find(x => x[0] === e.layer); if (s) try { localStorage.setItem(s[1], '0'); } catch (err) { }
  if (e.layer === covLayer) covLegend.remove();
  refreshLegend();
});

// ---------- cosa mostra la mappa: i dispositivi (tracce, percorsi, copertura) oppure la rete MeshCore
// (nodi e collegamenti). Una cosa alla volta: i livelli non si sovrappongono. La scelta resta nel browser.
export let mapMode = 'trk';
let netFitted = false;
export function setMapMode(mode) {
  const guest = !me || me.role === 'guest';
  if (guest) mode = 'trk';
  [routeLayer, covLayer, netLayer].forEach(l => { layersCtl.removeLayer(l); map.removeLayer(l); });
  covLegend.remove();
  mapMode = mode;
  document.body.classList.toggle('map-net', mode === 'net');
  document.querySelectorAll('#map-mode button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.mode === mode)));
  if (!guest) try { localStorage.setItem('mapMode', mode); } catch (e) { }   // l'ospite non sceglie: non si ricorda niente
  const saved = (k, def) => { try { const v = localStorage.getItem(k); return v == null ? def : v === '1'; } catch (e) { return def; } };
  if (mode === 'net') {
    map.removeLayer(trackLayer);
    netLayer.addTo(map);
    if (netData) drawNetwork();
    loadNetwork(true);
  } else {
    trackLayer.addTo(map);
    if (hooks.fitTracks) hooks.fitTracks();
    if (me && me.role !== 'guest') {   // i livelli dei dispositivi dal menu dei livelli (overlayadd li carica)
      layersCtl.addOverlay(routeLayer, 'Percorsi'); if (saved('routeLayer', true)) routeLayer.addTo(map);
      layersCtl.addOverlay(covLayer, 'Copertura'); if (saved('covLayer', false)) covLayer.addTo(map);
    }
  }
  refreshLegend();
}
document.querySelectorAll('#map-mode button').forEach(b => { b.onclick = () => { if (b.dataset.mode !== mapMode) setMapMode(b.dataset.mode); }; });

// pulsante sulla mappa: un'icona SVG, un'etichetta per i lettori di schermo
function mapButton(cls, title, svg, onClick, position = 'topleft') {
  const C = L.Control.extend({
    options: { position },
    onAdd() {
      const box = L.DomUtil.create('div', 'leaflet-bar ' + cls);
      const a = L.DomUtil.create('a', '', box);
      a.href = '#'; a.title = title; a.setAttribute('role', 'button'); a.setAttribute('aria-label', title);
      a.innerHTML = svg;
      L.DomEvent.disableClickPropagation(box);
      L.DomEvent.on(a, 'click', e => { L.DomEvent.preventDefault(e); onClick(a); });
      return box;
    },
  });
  return new C();
}
// pulisci tracce (solo admin)
mapButton('admin-only clear-ctl ic-ctl', 'Pulisci tracce', '<svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/></svg>',
  () => hooks.clearTracks && hooks.clearTracks(null)).addTo(map);
// riproduci la traccia
mapButton('pb-ctl ic-ctl', 'Riproduci la traccia', '<svg viewBox="0 0 24 24"><path d="M7 5v14l11-7z"/></svg>', () => pbOpen()).addTo(map);

// ---------- distanze
const R = 6371000;
export function distM(a, b) {
  const r = Math.PI / 180, dLat = (b.lat - a.lat) * r, dLon = (b.lon - a.lon) * r;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}
const fmtDist = m => m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toLocaleString('it-IT', { maximumFractionDigits: m < 10000 ? 2 : 1 })} km`;
const fmtDur = s => s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : `${Math.floor(s / 3600)} h ${Math.round(s % 3600 / 60)} min`;

// ---------- percorsi
export const hopsText = h => h == null || h < 0 ? 'percorso sconosciuto (flood)' : h === 0 ? 'sentito direttamente' : `${h} salt${h === 1 ? 'o' : 'i'}`;
const routeName = n => n.name ? n.name + (n.ambiguous ? '?' : '') : n.hash;
export function routeText(r) {
  if (!r) return null;
  if (r.hops < 0) return 'percorso sconosciuto (flood)';
  if (r.hops === 0 || !r.nodes.length) return 'diretto dal gateway';
  return 'via ' + r.nodes.map(routeName).join(' → ');
}
export function drawRoutes(trackers) {
  routeLayer.clearLayers();
  trackers.forEach(t => {
    const r = t.route, p = t.last_position;
    if (!r || r.hops < 0 || !p) return;
    const pts = [];
    if (r.gateway && r.gateway.lat != null) pts.push([r.gateway.lat, r.gateway.lon]);
    r.nodes.forEach(n => { if (n.lat != null) pts.push([n.lat, n.lon]); });
    pts.push([p.lat, p.lon]);
    if (pts.length < 2) return;
    const missing = r.nodes.filter(n => n.lat == null).length;
    L.polyline(pts, { renderer: canvas, color: t.color, weight: 2, opacity: .9, dashArray: '2 7', lineCap: 'round' })
      .bindPopup(() => el('div', {}, el('strong', { textContent: `Percorso di ${t.label}` }), el('br'),
        [r.gateway ? r.gateway.name : 'gateway', ...r.nodes.map(routeName), t.label].join(' → '), el('br'),
        `${hopsText(r.hops)} · ${fmtTs(r.ts)}`, missing ? el('br') : null,
        missing ? `${missing} ripetitor${missing === 1 ? 'e' : 'i'} senza posizione: linea approssimata` : null))
      .addTo(routeLayer);
  });
}

// ---------- tracce dei dispositivi
// Popup di un punto: ora, batteria, quota, da dove arriva, ripetitori attraversati,
// distanza e velocità dal punto precedente.
function pointPopup(t, q, prev) {
  const rows = [];
  const row = (k, v) => rows.push(el('div', {}, el('span', { textContent: k }), el('b', { textContent: v })));
  if (q.batt_v != null) row('Batteria', q.batt_v.toFixed(2) + ' V');
  if (q.alt != null) row('Quota', Math.round(q.alt) + ' m');
  row('Fonte', q.src === 'advert' ? 'advert del dispositivo' : 'risposta alla richiesta');
  if (q.hops != null) row('Percorso', q.hops < 0 ? 'flood' : q.hops === 0 ? 'diretto dal gateway' : q.via ? 'via ' + q.via.join(' → ') : hopsText(q.hops));
  if (prev) {
    const d = distM(prev, q), dt = q.ts - prev.ts;
    row('Dal punto prima', `${fmtDist(d)} in ${fmtDur(dt)}`);
    if (dt > 0 && d > 30) row('Velocità media', `${(d / dt * 3.6).toLocaleString('it-IT', { maximumFractionDigits: 1 })} km/h`);
  }
  return el('div', { className: 'pt-pop' }, el('strong', { textContent: t.label }), el('div', { className: 'when', textContent: fmtTs(q.ts) }),
    el('div', { className: 'kv' }, ...rows),
    el('a', { href: mapsUrl(q.lat, q.lon), target: '_blank', rel: 'noopener', textContent: 'Apri in Google Maps' }));
}
export const lastMarkers = {};
let lastTrackers = [];
// con un periodo personalizzato si mostra solo quello che sta dentro: niente "ultima posizione" di ripiego
let showLast = true;
export const setShowLast = on => { showLast = on; };
// cut: durante la riproduzione si disegna solo fino a quell'istante, con il dispositivo nel punto interpolato
// firma delle tracce: se non è cambiato niente (aggiornamenti in tempo reale di altro) non si ridisegna,
// così i popup aperti restano aperti e il telefono non rifà il lavoro
let drawnSig = null, drawnAll = [];
const tracksSig = trackers => JSON.stringify([showLast, trackers.map(t => [t.id, t.color, t.label, t.track.length, t.track.length ? t.track.at(-1).ts : 0,
  t.track.length ? t.track[0].ts : 0, t.last_position ? t.last_position.ts : 0])]);
export function drawTracks(trackers, cut = null) {
  lastTrackers = trackers;
  const sig = cut == null ? tracksSig(trackers) : null;
  if (sig && sig === drawnSig) {
    $('map-empty').hidden = drawnAll.length > 0 || emptyClosed === emptyKey();
    return drawnAll;
  }
  drawnSig = sig;
  trackLayer.clearLayers();
  const all = [];
  trackers.forEach(t => {
    let list = t.track.length ? t.track : (showLast && t.last_position ? [t.last_position] : []);
    if (cut != null) list = list.filter(q => q.ts <= cut);
    const pts = list.map(q => [q.lat, q.lon]); all.push(...pts);
    if (pts.length > 1) L.polyline(pts, { renderer: canvas, color: t.color, weight: 3, opacity: .85, interactive: false }).addTo(trackLayer);
    list.forEach((q, i) => {
      const last = cut == null && i === list.length - 1;
      const m = L.circleMarker([q.lat, q.lon], { renderer: canvas, radius: last ? 8 : 4, color: t.color, fillColor: last ? '#fff' : t.color, fillOpacity: last ? .9 : .5, weight: last ? 3 : 1 })
        .bindPopup(() => pointPopup(t, q, list[i - 1]))
        .addTo(trackLayer);
      if (last) lastMarkers[t.id] = m;
    });
    if (cut != null) {
      const head = headAt(t.track, cut);
      if (head) L.circleMarker(head, { renderer: canvas, radius: 9, color: t.color, fillColor: '#fff', fillOpacity: .95, weight: 3, interactive: false }).addTo(trackLayer);
    }
  });
  $('map-empty').hidden = cut != null || all.length > 0 || emptyClosed === emptyKey();
  if (cut == null) drawnAll = all;
  return all;
}
export const forgetTracks = () => { drawnSig = null; };
// l'avviso chiuso resta chiuso finché non cambia (altro periodo)
let emptyClosed = null;
const emptyKey = () => $('map-empty-text').textContent + $('map-empty').dataset.range;
$('map-empty-x').onclick = () => { emptyClosed = emptyKey(); $('map-empty').hidden = true; };
function headAt(track, ts) {
  if (!track.length || ts < track[0].ts) return null;
  const i = track.findIndex(q => q.ts > ts);
  if (i < 0) return [track.at(-1).lat, track.at(-1).lon];
  const a = track[i - 1], b = track[i], f = (ts - a.ts) / (b.ts - a.ts || 1);
  return [a.lat + (b.lat - a.lat) * f, a.lon + (b.lon - a.lon) * f];
}

// ---------- riproduzione della traccia: cursore nel tempo, play/pausa, velocità
const pb = { on: false, playing: false, t: 0, t0: 0, t1: 0, raf: 0, last: 0 };
const PB_SECONDS = 30;   // a 1× tutto il periodo scorre in 30 secondi
function pbRange() {
  const ts = lastTrackers.flatMap(t => t.track.map(q => q.ts));
  return ts.length >= 2 ? [Math.min(...ts), Math.max(...ts)] : null;
}
function pbOpen() {
  const r = pbRange();
  if (!r) { $('map-empty').hidden = false; return; }
  [pb.t0, pb.t1] = r; pb.on = true;
  if (!(pb.t >= pb.t0 && pb.t < pb.t1)) pb.t = pb.t0;
  $('pb').hidden = false; document.body.classList.add('pb-on');
  const s = $('pb-slider'); s.min = pb.t0; s.max = pb.t1; s.step = Math.max(1, Math.round((pb.t1 - pb.t0) / 1000));
  pbDraw(); pbPlay(true);
  $('pb-play').focus();
}
function pbClose() {
  pbPlay(false); pb.on = false; drawnSig = null;
  $('pb').hidden = true; document.body.classList.remove('pb-on');
  drawTracks(lastTrackers);
}
function pbDraw() {
  $('pb-slider').value = pb.t;
  const d = new Date(pb.t * 1000);
  $('pb-time').textContent = d.toLocaleDateString('it-IT', { day: '2-digit', month: '2-digit' }) + ' ' + d.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  drawTracks(lastTrackers, pb.t);
}
function pbPlay(on) {
  pb.playing = on;
  cancelAnimationFrame(pb.raf);
  $('pb-play').textContent = on ? '❚❚' : '▶';
  $('pb-play').setAttribute('aria-label', on ? 'Pausa' : 'Riproduci');
  if (!on) return;
  if (pb.t >= pb.t1) pb.t = pb.t0;
  pb.last = performance.now();
  const step = now => {
    const dt = (now - pb.last) / 1000; pb.last = now;
    pb.t = Math.min(pb.t1, pb.t + (pb.t1 - pb.t0) / PB_SECONDS * (+$('pb-speed').value) * dt);
    pbDraw();
    if (pb.t >= pb.t1) { pbPlay(false); return; }
    pb.raf = requestAnimationFrame(step);
  };
  pb.raf = requestAnimationFrame(step);
}
$('pb-play').onclick = () => pbPlay(!pb.playing);
$('pb-close').onclick = pbClose;
$('pb-slider').oninput = e => { pbPlay(false); pb.t = +e.target.value; pbDraw(); };
$('pb').addEventListener('keydown', e => { if (e.key === 'Escape') pbClose(); });
// dati nuovi mentre si riproduce: il periodo si allarga, il cursore resta dov'è
export function redrawTracks(trackers) {
  if (!pb.on) return drawTracks(trackers);
  lastTrackers = trackers;
  const r = pbRange();
  if (!r) { pbClose(); return []; }
  [pb.t0, pb.t1] = r; $('pb-slider').min = pb.t0; $('pb-slider').max = pb.t1;
  pb.t = Math.min(Math.max(pb.t, pb.t0), pb.t1);
  pbDraw();
  return [];
}

// ---------- mappa della rete: nodi con posizione e collegamenti tra vicini
export const snrColor = v => v == null ? '#8e8e93' : v >= 5 ? '#30d158' : v >= 0 ? '#ffd60a' : '#ff9f0a';
const PATH_COLOR = '#bf5af2';
const HEARD_COLOR = '#0a84ff';
let netHidden = [];   // ripetitori dei percorsi senza posizione: i loro tratti non si possono disegnare
const NODE_CLS = { 'ripetitore': 'rep', 'companion': 'cmp', 'room server': 'room' };
// Si parte con i soli nodi: i collegamenti (vicini, traffico sentito, percorsi della rubrica) si accendono
// dai pulsanti sopra la mappa, quando servono. A ogni apertura della pagina si riparte dai nodi.
const netShow = { nb: false, heard: false, path: false };
const KIND = { neighbour: 'nb', direct: 'nb', heard: 'heard', path: 'path' };
let netData = null, netSig = null, netAt = 0, netBusy = false;
// force: cambio di modalità o pulsante; altrimenti (aggiornamenti in tempo reale) al massimo ogni 30 secondi,
// e si ridisegna solo se la rete è cambiata
export async function loadNetwork(force = false) {
  if (!me || me.role === 'guest' || !map.hasLayer(netLayer)) return;
  if (netData && !force && Date.now() - netAt < 30000) return;
  if (netBusy) return;
  netBusy = true;
  let n; try { n = await api('/api/network'); } catch (e) { return; } finally { netBusy = false; }
  netAt = Date.now();
  const sig = JSON.stringify(n, (k, v) => k === 'secs_ago' ? undefined : v);
  netData = n;
  if (sig === netSig && netLayer.getLayers().length) return;
  netSig = sig;
  drawNetwork();
}
function netButtons() {
  const n = netData, cnt = { nb: 0, heard: 0, path: 0 };
  if (n) n.links.forEach(l => { const k = KIND[l.kind]; if (k) cnt[k]++; });
  document.querySelectorAll('#net-show button').forEach(b => {
    const k = b.dataset.k;
    b.setAttribute('aria-pressed', String(netShow[k]));
    b.disabled = !cnt[k];
    b.querySelector('small').textContent = n ? String(cnt[k]) : '';
    b.title = b.title.replace(/ \(nessuno.*\)$/, '') + (n && !cnt[k] ? ' (nessuno conosciuto)' : '');
  });
}
document.querySelectorAll('#net-show button').forEach(b => {
  b.onclick = () => { netShow[b.dataset.k] = !netShow[b.dataset.k]; drawNetwork(); };
});
function drawNetwork() {
  const n = netData;
  netButtons();
  if (!n || !map.hasLayer(netLayer)) return;
  netLayer.clearLayers();
  const routesText = l => {
    const r = l.routes || [];
    if (!r.length) return null;
    const shown = r.slice(0, 6).join(', ') + (r.length > 6 ? ` e altri ${r.length - 6}` : '');
    return `percorso verso ${shown}` + (l.ambiguous ? ' (ripetitore riconosciuto dal prefisso: potrebbe essere un altro)' : '');
  };
  // prima i percorsi della rubrica (sotto), poi i tratti sentiti, i diretti e i vicini con SNR (sopra)
  const order = { path: 0, heard: 1, direct: 2, neighbour: 3 };
  n.links.filter(l => netShow[KIND[l.kind]]).sort((a, b) => order[a.kind] - order[b.kind]).forEach(l => {
    const direct = l.kind === 'direct', path = l.kind === 'path', heard = l.kind === 'heard';
    const uses = (l.routes || []).length;
    const style = heard ? { color: HEARD_COLOR, weight: Math.min(6, 1.5 + Math.log10(1 + l.heard) * 1.5), opacity: .8, dashArray: null }
      : path ? { color: PATH_COLOR, weight: Math.min(6, 2 + Math.log2(1 + uses)), opacity: .75, dashArray: l.ambiguous ? '2 6' : '8 6' }
        : direct ? { color: '#8e8e93', weight: 2, opacity: .85, dashArray: '5 6' }
          : { color: snrColor(l.snr), weight: 3, opacity: .85, dashArray: null };
    const lines = [direct ? 'sentito direttamente dal gateway'
      : heard ? 'sentiti tra loro: tratto letto nei pacchetti ricevuti'
        : path ? `tratto usato da ${uses} percors${uses === 1 ? 'o' : 'i'} della rubrica`
          : `vicini · SNR ${l.snr != null ? (+l.snr).toFixed(1) + ' dB' : '—'} · sentito ${l.secs_ago != null ? fmtAgo(Date.now() / 1000 - l.secs_ago) : '—'}`];
    if (l.heard) lines.push(`${l.heard} pacchett${l.heard === 1 ? 'o' : 'i'} in 7 giorni · l'ultimo ${fmtAgo(l.heard_ts)}`);
    if (heard && l.ambiguous) lines.push('ripetitore riconosciuto dal prefisso: potrebbe essere un altro');
    if (routesText(l)) lines.push(routesText(l));
    L.polyline([l.from, l.to], { ...style, renderer: canvas })
      .bindPopup(() => el('div', {}, el('strong', { textContent: `${l.a} ↔ ${l.b}` }), ...lines.flatMap(t => [el('br'), t])))
      .addTo(netLayer);
  });
  netHidden = n.hidden || [];
  refreshLegend();
  // la prima volta inquadra la rete: gateway e nodi con posizione
  const pts = n.nodes.map(c => [c.lat, c.lon]).concat(n.gateway ? [[n.gateway.lat, n.gateway.lon]] : []);
  if (!netFitted && pts.length > 1) { map.fitBounds(pts, { padding: [40, 40], maxZoom: 13 }); netFitted = true; }
  const icon = cls => L.divIcon({ className: 'node-ic ' + cls, html: '<span></span>', iconSize: [22, 22] });
  n.nodes.forEach(c => {
    L.marker([c.lat, c.lon], { icon: icon(NODE_CLS[c.type] || 'oth'), title: c.name, alt: c.name })
      .bindPopup(() => el('div', {}, el('strong', { textContent: c.name }), el('br'), `${c.type} · ${hopsText(c.hops)}${c.in_contacts === false ? ' · non in rubrica' : ''}`, el('br'),
        `ultimo advert ${c.last_advert ? fmtTs(c.last_advert) : '—'}`))
      .addTo(netLayer);
  });
  if (n.gateway) L.marker([n.gateway.lat, n.gateway.lon], { icon: icon('gw'), title: n.gateway.name, alt: n.gateway.name, zIndexOffset: 500 })
    .bindPopup(() => el('div', {}, el('strong', { textContent: n.gateway.name || 'Gateway' }), el('br'), 'gateway (radio collegata al Raspberry)'))
    .addTo(netLayer);
}

// ---------- mappa della copertura: dove il dispositivo risponde e dove no (solo con login)
let covDays = 30;
try { covDays = +localStorage.getItem('covDays') || 30; } catch (e) { }
const covColor = r => r >= .8 ? '#30d158' : r >= .5 ? '#ffd60a' : r > 0 ? '#ff9f0a' : '#ff453a';
const covLegend = L.control({ position: 'bottomleft' });
covLegend.onAdd = () => {
  const d = L.DomUtil.create('div', 'net-legend cov-legend');
  const sel = el('select', { title: 'Periodo della copertura', ariaLabel: 'Periodo della copertura' }, ...[7, 30, 90, 365].map(n => el('option', { value: n, textContent: n === 365 ? 'un anno' : `${n} giorni`, selected: n === covDays })));
  sel.onchange = () => { covDays = +sel.value; try { localStorage.setItem('covDays', covDays); } catch (e) { } loadCoverage(); };
  d.append(el('b', { textContent: 'Copertura ' }), sel, el('br'));
  d.insertAdjacentHTML('beforeend', '<i style="background:#3ccf8e"></i>risponde ≥ 80%<br><i style="background:#e8c547"></i>50–80%<br>'
    + '<i style="background:#ff7a45"></i>meno del 50%<br><i style="background:#e5484d"></i>mai<br><span class="cov-note"></span>');
  L.DomEvent.disableClickPropagation(d);
  return d;
};
export async function loadCoverage() {
  if (!me || me.role === 'guest' || !map.hasLayer(covLayer)) return;
  let cv; try { cv = await api('/api/coverage?days=' + covDays); } catch (e) { return; }
  covLayer.clearLayers();
  cv.cells.forEach(c => {
    const n = c.ok + c.fail, r = c.ok / n;
    L.rectangle(c.bounds, { renderer: canvas, color: covColor(r), weight: 1, opacity: .7, fillColor: covColor(r), fillOpacity: Math.min(.65, .25 + n * .04) })
      .bindPopup(() => el('div', {}, el('strong', { textContent: `Risposte ${c.ok} su ${n} (${Math.round(r * 100)}%)` }), el('br'),
        c.hops != null ? `salti medi ${c.hops}` : 'nessuna risposta qui', el('br'), `ultima richiesta ${fmtTs(c.last)}`))
      .addTo(covLayer);
  });
  const note = document.querySelector('.cov-note');
  if (note) note.textContent = cv.polls ? `${cv.polls} richieste, celle di ${cv.cell_m} m` : 'nessun dato nel periodo';
}

// ---------- legenda: spiega tutto quello che è disegnato adesso (dispositivi, percorsi, rete)
let legendOpen = false;
// sul telefono parte chiusa: aperta copre mezza mappa (si apre col pulsante Legenda)
try { legendOpen = !isPhone() && localStorage.getItem('legend') === '1'; } catch (e) { }
const legendCtl = L.control({ position: 'topright' });
legendCtl.onAdd = () => {
  const box = L.DomUtil.create('div', 'legend-ctl');
  const btn = el('button', { className: 'legend-btn', textContent: 'Legenda', ariaLabel: 'Legenda della mappa' });
  btn.setAttribute('aria-expanded', String(legendOpen));
  const panel = el('div', { className: 'legend-panel', id: 'legend-panel' });
  panel.hidden = !legendOpen;
  btn.onclick = () => {
    legendOpen = !legendOpen; panel.hidden = !legendOpen; btn.setAttribute('aria-expanded', String(legendOpen));
    try { localStorage.setItem('legend', legendOpen ? '1' : '0'); } catch (e) { }
    refreshLegend();
  };
  box.append(btn, panel);
  L.DomEvent.disableClickPropagation(box);
  L.DomEvent.disableScrollPropagation(box);
  return box;
};
legendCtl.addTo(map);
const lgLine = (color, text, dash) => el('div', { className: 'lg' }, (() => { const i = el('i', { className: 'line' + (dash ? ' dash' : '') }); i.style.borderColor = color; return i; })(), text);
const lgIcon = (cls, text) => el('div', { className: 'lg' }, el('span', { className: 'node-ic ' + cls }, el('span')), text);
export function refreshLegend() {
  const panel = $('legend-panel');
  if (!panel || panel.hidden) return;
  const parts = [];
  if (map.hasLayer(trackLayer)) {
    parts.push(el('b', { textContent: 'Dispositivi' }));
    if (!lastTrackers.length) parts.push(el('div', { className: 'lg muted', textContent: 'nessun dispositivo' }));
    lastTrackers.forEach(t => parts.push(lgLine(t.color, t.label)));
    parts.push(el('div', { className: 'lg' }, el('i', { className: 'pt last' }), 'ultima posizione'),
      el('div', { className: 'lg' }, el('i', { className: 'pt' }), 'posizioni precedenti (tocca per i dettagli)'));
  }
  if (map.hasLayer(routeLayer)) parts.push(lgLine('#d1d1d6', 'percorso dell\'ultima risposta (via ripetitori)', true));
  if (map.hasLayer(netLayer)) {
    parts.push(el('b', { textContent: 'Rete MeshCore' }),
      lgIcon('gw', 'gateway'), lgIcon('rep', 'ripetitore'), lgIcon('cmp', 'companion'), lgIcon('room', 'room server'), lgIcon('oth', 'altro'));
    if (netShow.nb) parts.push(lgLine('#30d158', 'vicini tra ripetitori, SNR ≥ 5 dB'), lgLine('#ffd60a', 'SNR 0–5 dB'), lgLine('#ff9f0a', 'SNR < 0 dB'),
      lgLine('#8e8e93', 'sentito direttamente dal gateway', true));
    if (netShow.heard) parts.push(lgLine(HEARD_COLOR, 'sentiti tra loro nei pacchetti (più spesso = più traffico)'));
    if (netShow.path) parts.push(lgLine(PATH_COLOR, 'percorso salvato in rubrica', true));
    if (!netShow.nb && !netShow.heard && !netShow.path) parts.push(el('div', { className: 'lg muted', textContent: 'Collegamenti e traffico dai pulsanti Vicini, Traffico e Percorsi, in alto.' }));
    if (netHidden.length) parts.push(el('div', { className: 'lg muted', textContent: `non disegnati (senza posizione o sconosciuti): ${netHidden.slice(0, 5).join(', ')}${netHidden.length > 5 ? ` e altri ${netHidden.length - 5}` : ''}` }));
  }
  if (map.hasLayer(covLayer)) parts.push(el('b', { textContent: 'Copertura' }), el('div', { className: 'lg muted', textContent: 'colori e periodo nel riquadro in basso a sinistra' }));
  if (me && me.role !== 'guest') parts.push(el('div', { className: 'lg muted', textContent: mapMode === 'net'
    ? 'Le tracce dei dispositivi da «Dispositivi», in alto.' : 'Percorsi e copertura dal pulsante dei livelli; nodi e collegamenti da «Rete», in alto.' }));
  panel.replaceChildren(...parts);
  fitLegend();
}
// la legenda resta dentro la mappa: sotto ci sono i riquadri dei dispositivi (telefono) e l'attribuzione
export function fitLegend() {
  const panel = $('legend-panel');
  if (!panel || panel.hidden) return;
  const box = map.getContainer().getBoundingClientRect(), top = panel.getBoundingClientRect().top;
  const sum = parseFloat(getComputedStyle($('mapwrap')).getPropertyValue('--sum-h')) || 44;
  const below = isPhone() && mapMode === 'trk' ? sum + 36 : 30;
  panel.style.setProperty('--legend-max', Math.max(120, Math.floor(box.bottom - top - below)) + 'px');
}
map.on('resize', fitLegend);
