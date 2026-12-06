// MeshWatch — scheda Statistiche: andamento della rete, nodi, disponibilità, confronto,
// batteria e collegamenti dei ripetitori. Grafici in SVG disegnati alla larghezza reale.
import { $, el, live, api, put, action, toast, setBusy, fmtAgo, fmtTs, fmtUp, dot, mapsUrl } from './core.js';
import { spark } from './nodes.js';
const SVGNS = 'http://www.w3.org/2000/svg';
const sv = (tag, attrs = {}, ...kids) => {
  const e = document.createElementNS(SVGNS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  e.append(...kids.filter(k => k != null));
  return e;
};
const fmtN = (v, dec = 0) => v == null ? '—' : (+v).toLocaleString('it-IT', { minimumFractionDigits: dec, maximumFractionDigits: dec });
const stDay = d => { const [, m, g] = d.split('-'); return `${g}/${m}`; };
const fmtHour = ts => new Date(ts * 1000).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
const dayLab = ts => { const d = new Date(ts * 1000); return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`; };
const fmtDate = ts => ts ? new Date(ts * 1000).toLocaleDateString('it-IT', { day: '2-digit', month: '2-digit', year: 'numeric' }) : '—';
const WEEKDAYS = ['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom'];
const WEEKDAYS_FULL = ['lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica'];
// rampa sequenziale (un solo blu, dal vicino allo sfondo al più chiaro) e colori di stato
const RAMP = ['#0a3a70', '#0b4f9a', '#0a66cc', '#0a84ff', '#409cff', '#8ac2ff'];
const ST_COLORS = { good: '#30d158', warn: '#ffd60a', serious: '#ff9f0a', crit: '#ff453a', none: '#3a3a3c' };
// nodi attivi al giorno: una tinta per parte (ripetitori, altri già noti, nuovi)
const SEG = [{ k: 'reps', color: '#0a84ff', label: 'ripetitori' }, { k: 'others', color: '#5e5ce6', label: 'altri nodi' }, { k: 'new', color: '#30d158', label: 'nuovi' }];
// distanze: colore per fonte del collegamento
const KIND = { diretto: ['#30d158', 'sentito dal gateway'], vicini: ['#0a84ff', 'vicini dei ripetitori'], pacchetti: ['#bf5af2', 'percorsi dei pacchetti'] };
const fmtKm = v => v == null ? '—' : v < 1 ? fmtN(v * 1000, 0) + ' m' : fmtN(v, v < 10 ? 2 : 1) + ' km';
const fmtDur = s => s == null ? '—' : s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : s < 2 * 86400 ? `${fmtN(s / 3600, s < 36000 ? 1 : 0)} ore` : `${fmtN(s / 86400, 1)} giorni`;
const perText = () => `ultimi ${stats.days} giorni`;

let stats = null, statsAt = 0, statsTimer = null, statsBusy = false;
const stView = { nodeFilter: 'all', nodeSort: { key: 'last_seen', asc: false }, cmpSort: { key: 'name', asc: true },
  distSort: { key: 'km', asc: false }, nodesAll: false, linksAll: false, topoAll: false, distAll: false };
// il periodo scelto resta salvato nel browser
try { const d = localStorage.getItem('st-days'); if (['7', '30', '90'].includes(d)) $('st-days').value = d; } catch (e) { /* senza localStorage */ }

// ---------- tooltip unico per tutti i grafici (mouse e dito)
const tipEl = $('st-tip');
function moveTip(e) {
  const pad = 14, w = tipEl.offsetWidth, h = tipEl.offsetHeight;
  let x = e.clientX + pad, y = e.clientY + pad;
  if (x + w > innerWidth - 8) x = Math.max(8, e.clientX - w - pad);
  if (y + h > innerHeight - 8) y = Math.max(8, e.clientY - h - pad);
  tipEl.style.left = x + 'px'; tipEl.style.top = y + 'px';
}
function showTip(e, lines) {
  if (!lines) return hideTip();
  const [head, ...rest] = Array.isArray(lines) ? lines : [lines];
  tipEl.replaceChildren(el('b', { textContent: head }), rest.length ? '\n' + rest.join('\n') : '');
  tipEl.hidden = false; moveTip(e);
}
function hideTip() { tipEl.hidden = true; }
function bindTip(node, fn) {
  node.addEventListener('pointerenter', e => showTip(e, fn(e)));
  node.addEventListener('pointermove', e => { if (!tipEl.hidden) moveTip(e); });
  node.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') hideTip(); });
  node._tipped = true;
}
document.addEventListener('pointerdown', e => { if (!e.target._tipped) hideTip(); }, true);
$('stats-scroll').addEventListener('scroll', hideTip, { passive: true });

// ---------- grafici: disegnati quando il contenitore è nella pagina, ridisegnati se cambia la larghezza
const charts = [];
function chartBox(draw, cls = '') {
  const box = el('div', { className: 'st-plot ' + cls });
  box._draw = draw; charts.push(box);
  return box;
}
function drawCharts() {
  for (let i = charts.length - 1; i >= 0; i--) {
    const b = charts[i];
    if (!b.isConnected) { charts.splice(i, 1); continue; }
    const w = Math.round(b.clientWidth);
    if (!w || w === b._w) continue;
    b._w = w; b.replaceChildren(b._draw(w));
  }
}
let resizeT = null;
addEventListener('resize', () => { clearTimeout(resizeT); resizeT = setTimeout(drawCharts, 150); });

function niceMax(v) {
  if (!(v > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
}
// colonne verticali: una per giorno o per ora
function barChart(items, { value, tip, xlab, h = 130, fmt = v => fmtN(v) }) {
  return w => {
    const padL = 36, padR = 4, padT = 8, padB = 18, pw = w - padL - padR, ph = h - padT - padB;
    const vals = items.map(value), max = niceMax(Math.max(0, ...vals.map(v => v || 0)));
    const svg = sv('svg', { class: 'st-svg', width: w, height: h, viewBox: `0 0 ${w} ${h}` });
    for (const f of [0, 0.5, 1]) {
      const y = padT + ph - f * ph;
      svg.append(sv('line', { class: f ? 'grid-l' : 'base-l', x1: padL, x2: w - padR, y1: y, y2: y }),
        sv('text', { x: padL - 5, y: y + 3.5, 'text-anchor': 'end' }, fmt(max * f)));
    }
    const step = pw / items.length, bw = Math.max(1, step - 2);
    items.forEach((it, i) => {
      const x = padL + i * step + (step - bw) / 2, v = vals[i] || 0, bh = v / max * ph, y0 = padT + ph;
      const hit = sv('rect', { class: 'hit', x: padL + i * step, y: padT, width: step, height: ph });
      bindTip(hit, () => tip(it));
      svg.append(hit);
      if (bh > 0) {
        const r = Math.min(4, bw / 2, bh), y = y0 - bh;
        svg.append(sv('path', { class: 'bar', d: `M${x},${y0}V${y + r}Q${x},${y} ${x + r},${y}H${x + bw - r}Q${x + bw},${y} ${x + bw},${y + r}V${y0}Z` }));
      } else svg.append(sv('g'));   // segnaposto: l'evidenziazione al passaggio resta allineata
      const lab = xlab(it, i);
      if (lab) svg.append(sv('text', { x: padL + i * step + step / 2, y: h - 4, 'text-anchor': 'middle' }, lab));
    });
    return svg;
  };
}
// colonne divise in parti sovrapposte (segs: [{k, color, label}])
function stackChart(items, segs, { tip, xlab, h = 130 }) {
  return w => {
    const padL = 36, padR = 4, padT = 8, padB = 18, pw = w - padL - padR, ph = h - padT - padB;
    const tot = it => segs.reduce((a, sg) => a + (it[sg.k] || 0), 0);
    const max = niceMax(Math.max(0, ...items.map(tot)));
    const svg = sv('svg', { class: 'st-svg', width: w, height: h, viewBox: `0 0 ${w} ${h}` });
    for (const f of [0, 0.5, 1]) {
      const y = padT + ph - f * ph;
      svg.append(sv('line', { class: f ? 'grid-l' : 'base-l', x1: padL, x2: w - padR, y1: y, y2: y }),
        sv('text', { x: padL - 5, y: y + 3.5, 'text-anchor': 'end' }, fmtN(max * f)));
    }
    const step = pw / items.length, bw = Math.max(1, step - 2);
    items.forEach((it, i) => {
      const x = padL + i * step + (step - bw) / 2, g = sv('g', { class: 'stack' });
      let y = padT + ph;
      for (const sg of segs) {
        const v = it[sg.k] || 0, bh = v / max * ph;
        if (bh > 0) { y -= bh; g.append(sv('rect', { x, y, width: bw, height: Math.max(0.5, bh - (y > padT ? 0.5 : 0)), fill: sg.color, rx: Math.min(2, bw / 3) })); }
      }
      const hit = sv('rect', { class: 'hit', x: padL + i * step, y: padT, width: step, height: ph });
      bindTip(hit, () => tip(it));
      svg.append(g, hit);
      const lab = xlab(it, i);
      if (lab) svg.append(sv('text', { x: padL + i * step + step / 2, y: h - 4, 'text-anchor': 'middle' }, lab));
    });
    return svg;
  };
}
const segLegend = segs => el('div', { className: 'st-legend' }, ...segs.flatMap(sg => {
  const sw = el('span', { className: 'sw' }); sw.style.background = sg.color; return [sw, el('span', { textContent: sg.label + '  ' })];
}));
// fondo scala "tondo" ma vicino al massimo (21 km → 25, non 50)
function niceStep(v) {
  if (!(v > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p;
  return [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find(x => f <= x) * p;
}
// punti sparsi: pts = [{x, y, color, tip}]
function scatter(pts, { h = 210, fmtX = v => fmtN(v), fmtY = v => fmtN(v), xLabel = '' }) {
  return w => {
    if (!pts.length) return el('p', { className: 'muted', textContent: 'Nessun collegamento con il segnale misurato.' });
    const padL = 44, padR = 10, padT = 10, padB = 30, pw = w - padL - padR, ph = h - padT - padB;
    const xMax = niceStep(Math.max(...pts.map(p => p.x)) * 1.05);
    let lo = Math.floor(Math.min(...pts.map(p => p.y)) - 1), hi = Math.ceil(Math.max(...pts.map(p => p.y)) + 1);
    if (hi - lo < 4) { lo -= 2; hi += 2; }
    const X = v => padL + v / xMax * pw, Y = v => padT + ph - (v - lo) / (hi - lo) * ph;
    const svg = sv('svg', { class: 'st-svg', width: w, height: h, viewBox: `0 0 ${w} ${h}` });
    for (const f of [0, 0.5, 1]) {
      const v = lo + (hi - lo) * f;
      svg.append(sv('line', { class: f ? 'grid-l' : 'base-l', x1: padL, x2: w - padR, y1: Y(v), y2: Y(v) }),
        sv('text', { x: padL - 5, y: Y(v) + 3.5, 'text-anchor': 'end' }, fmtY(v)));
    }
    if (lo < 0 && hi > 0) svg.append(sv('line', { class: 'base-l', x1: padL, x2: w - padR, y1: Y(0), y2: Y(0), 'stroke-dasharray': '3 3' }));
    for (const f of [0, 0.25, 0.5, 0.75, 1]) svg.append(sv('text', { x: X(xMax * f), y: padT + ph + 13, 'text-anchor': f === 0 ? 'start' : f === 1 ? 'end' : 'middle' }, fmtX(xMax * f)));
    if (xLabel) svg.append(sv('text', { x: padL + pw / 2, y: h - 2, 'text-anchor': 'middle' }, xLabel));
    for (const p of pts) {
      const c = sv('circle', { cx: X(p.x), cy: Y(p.y), r: 4.5, fill: p.color, 'fill-opacity': 0.85, stroke: '#1c1c1e', 'stroke-width': 1 });
      const hit = sv('circle', { class: 'hit', cx: X(p.x), cy: Y(p.y), r: 10 });
      bindTip(hit, () => p.tip);
      svg.append(c, hit);
    }
    return svg;
  };
}

// linea nel tempo con mirino: pts = [[ts, valore]]
// dash: punti di una previsione, tratteggiati dopo l'ultimo valore misurato
// more: altre serie sugli stessi istanti [{ pts, color, label }], mostrate anche nel suggerimento
function lineChart(pts, { color = '#0a84ff', h = 120, fmt = v => fmtN(v, 1), thr = null, thrLabel = '', label = '', dash = null, dashColor = '#ff9f0a', more = [], floor = null }) {
  return w => {
    if (pts.length < 2) return el('p', { className: 'muted', textContent: 'Pochi dati nel periodo.' });
    const padL = 44, padR = 6, padT = 8, padB = 18, pw = w - padL - padR, ph = h - padT - padB;
    const t0 = pts[0][0], t1 = Math.max(pts.at(-1)[0], dash && dash.length ? dash.at(-1)[0] : 0);
    const vs = pts.map(p => p[1]).concat(thr != null ? [thr] : [], dash ? dash.map(p => p[1]) : [], ...more.map(m => m.pts.map(p => p[1])), floor != null ? [floor] : []);
    let lo = Math.min(...vs), hi = Math.max(...vs);
    if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
    const padV = (hi - lo) * 0.08; lo -= padV; hi += padV;
    if (floor != null) lo = Math.max(lo, floor);
    const X = t => padL + (t - t0) / (t1 - t0 || 1) * pw, Y = v => padT + ph - (v - lo) / (hi - lo) * ph;
    const svg = sv('svg', { class: 'st-svg', width: w, height: h, viewBox: `0 0 ${w} ${h}` });
    for (const f of [0, 0.5, 1]) {
      const v = lo + (hi - lo) * f, y = Y(v);
      svg.append(sv('line', { class: f ? 'grid-l' : 'base-l', x1: padL, x2: w - padR, y1: y, y2: y }),
        sv('text', { x: padL - 5, y: y + 3.5, 'text-anchor': 'end' }, fmt(v)));
    }
    const tlab = t1 - t0 > 2 * 86400 ? dayLab : fmtHour;
    [[t0, 'start'], [(t0 + t1) / 2, 'middle'], [t1, 'end']].forEach(([t, a]) =>
      svg.append(sv('text', { x: X(t), y: h - 4, 'text-anchor': a }, tlab(t))));
    if (thr != null) svg.append(sv('line', { class: 'thr', x1: padL, x2: w - padR, y1: Y(thr), y2: Y(thr) }),
      sv('text', { x: w - padR, y: Y(thr) - 4, 'text-anchor': 'end' }, thrLabel));
    for (const m of more) svg.append(sv('path', { d: m.pts.map(([t, v], i) => `${i ? 'L' : 'M'}${X(t).toFixed(1)},${Y(v).toFixed(1)}`).join(''),
      fill: 'none', stroke: m.color, 'stroke-width': 1.5, 'stroke-linejoin': 'round' }));
    svg.append(sv('path', { d: pts.map(([t, v], i) => `${i ? 'L' : 'M'}${X(t).toFixed(1)},${Y(v).toFixed(1)}`).join(''),
      fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'round' }));
    if (dash && dash.length) {
      const d = [pts.at(-1)].concat(dash);
      svg.append(sv('path', { d: d.map(([t, v], i) => `${i ? 'L' : 'M'}${X(t).toFixed(1)},${Y(v).toFixed(1)}`).join(''),
        fill: 'none', stroke: dashColor, 'stroke-width': 2, 'stroke-dasharray': '5 4' }));
      dash.forEach(([t, v]) => svg.append(sv('circle', { cx: X(t), cy: Y(v), r: 3, fill: '#1c1c1e', stroke: dashColor, 'stroke-width': 2 })));
    }
    const cross = sv('line', { class: 'cross', y1: padT, y2: padT + ph, visibility: 'hidden' });
    const dotM = sv('circle', { r: 4, fill: color, stroke: '#1c1c1e', 'stroke-width': 2, visibility: 'hidden' });
    const hit = sv('rect', { class: 'hit', x: padL, y: padT, width: pw, height: ph });
    const near = e => {
      const r = svg.getBoundingClientRect(), x = e.clientX - r.left;
      let best = all[0];
      for (const p of all) if (Math.abs(X(p[0]) - x) < Math.abs(X(best[0]) - x)) best = p;
      cross.setAttribute('x1', X(best[0])); cross.setAttribute('x2', X(best[0]));
      dotM.setAttribute('cx', X(best[0])); dotM.setAttribute('cy', Y(best[1]));
      cross.setAttribute('visibility', 'visible'); dotM.setAttribute('visibility', 'visible');
      return best;
    };
    const all = dash && dash.length ? pts.concat(dash) : pts;
    const txt = p => [`${label}${fmt(p[1])}`, ...more.map(m => { const q = m.pts.find(x => x[0] === p[0]); return q ? `${m.label}${fmt(q[1])}` : null; }).filter(Boolean),
      `${dayLab(p[0])} ${fmtHour(p[0])}` + (p[0] > pts.at(-1)[0] ? ' · previsione' : '')];
    hit.addEventListener('pointerenter', e => showTip(e, txt(near(e))));
    hit.addEventListener('pointermove', e => showTip(e, txt(near(e))));
    hit.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') { hideTip(); cross.setAttribute('visibility', 'hidden'); dotM.setAttribute('visibility', 'hidden'); } });
    hit._tipped = true;
    svg.append(cross, dotM, hit);
    return svg;
  };
}
function heatmap(heat, unit) {
  const vals = heat.flat().filter(v => v != null), max = Math.max(0, ...vals);
  const color = v => RAMP[Math.min(RAMP.length - 1, Math.floor(v / (max || 1) * RAMP.length))];
  const grid = el('div', { className: 'st-heat' }, el('span'));
  for (let hr = 0; hr < 24; hr++) grid.append(el('span', { className: 'hr', textContent: hr % 6 === 0 ? String(hr) : '' }));
  heat.forEach((row, d) => {
    grid.append(el('span', { className: 'lbl', textContent: WEEKDAYS[d] }));
    row.forEach((v, hr) => {
      const c = el('i', { className: v != null ? 'v' : '' });
      if (v != null) c.style.background = color(v);
      bindTip(c, () => [`${WEEKDAYS_FULL[d]}, ${String(hr).padStart(2, '0')}:00–${String(hr + 1).padStart(2, '0')}:00`,
        v == null ? 'nessun dato' : `${fmtN(v, v < 10 ? 1 : 0)} ${unit} all'ora in media`]);
      grid.append(c);
    });
  });
  // legenda con le soglie di ogni tinta: 0 · metà · massimo sotto la rampa
  const dec = max < 10 ? 1 : 0;
  const ramp = el('span', { className: 'ramp st-ramp' }, ...RAMP.map((c, k) => {
    const i = el('i'); i.style.background = c;
    bindTip(i, () => [`da ${fmtN(k / RAMP.length * max, dec)} a ${fmtN((k + 1) / RAMP.length * max, dec)} ${unit}/ora`]);
    return i;
  }));
  const ticks = el('span', { className: 'st-ticks' }, el('span', { textContent: '0' }), el('span', { textContent: fmtN(max / 2, dec) }),
    el('span', { textContent: fmtN(max, dec) }));
  const legend = el('div', { className: 'st-legend' }, el('span', { className: 'st-rampbox' }, ramp, ticks), el('span', { textContent: `${unit} all'ora` }));
  return el('div', {}, grid, legend);
}
function hbars(items, unit = 'pacchetti') {
  const max = Math.max(1, ...items.map(i => i.n)), tot = items.reduce((a, b) => a + b.n, 0);
  return el('div', { className: 'st-hbars' }, ...items.map(i => {
    const f = el('div', { className: 'fill' }); f.style.width = (i.n / max * 100).toFixed(1) + '%';
    const row = el('div', {}, el('span', { textContent: i.label }), el('div', { className: 'track' }, f),
      el('span', { className: 'n', textContent: fmtN(i.n) }));
    bindTip(row, () => [i.label, `${fmtN(i.n)} ${unit} · ${fmtN(i.n / tot * 100, 1)}% del totale`]);
    return row;
  }));
}
const stChart = (title, sub, body) => el('div', { className: 'st-chart' }, el('h3', { textContent: title }),
  sub ? el('p', { className: 'muted', textContent: sub }) : null, body);

// ---------- tabella ordinabile; col.worse = 'high' | 'low' segna il valore peggiore della colonna
function sortTable(cols, rows, sort, onSort, limit = Infinity) {
  const col = cols.find(c => c.k === sort.key) || cols[0];
  const get = c => r => c.sortv ? c.sortv(r) : r[c.k];
  const g = get(col);
  const sorted = rows.slice().sort((a, b) => {
    const x = g(a), y = g(b);
    if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1;
    const d = typeof x === 'string' ? x.localeCompare(y, 'it', { sensitivity: 'base' }) : x - y;
    return sort.asc ? d : -d;
  });
  const worst = {};
  for (const c of cols) {
    if (!c.worse) continue;
    const vs = rows.map(r => r[c.k]).filter(v => v != null);
    if (vs.length < 2) continue;
    const w = c.worse === 'high' ? Math.max(...vs) : Math.min(...vs);
    if (w !== (c.worse === 'high' ? Math.min(...vs) : Math.max(...vs))) worst[c.k] = w;
  }
  const head = el('tr', {}, ...cols.map(c => {
    const th = el('th', { textContent: c.t, className: (c.num ? 'num ' : '') + (c.k === col.k ? 'sorted' + (sort.asc ? ' asc' : '') : ''),
      title: c.title || 'Ordina' });
    th.onclick = () => { onSort(c.k === sort.key ? { key: c.k, asc: !sort.asc } : { key: c.k, asc: !!c.ascFirst }); };
    return th;
  }));
  const body = sorted.slice(0, limit).map(r => el('tr', {}, ...cols.map(c => {
    const v = r[c.k], td = el('td', { className: (c.num ? 'num ' : '') + (c.cls || '') });
    if (c.k in worst && v === worst[c.k]) { td.classList.add('worst'); td.title = 'Valore peggiore tra i ripetitori'; }
    const out = c.f ? c.f(r) : v == null ? '—' : String(v);
    td.append(out);
    return td;
  })));
  return el('table', { className: 'st-table' }, el('thead', {}, head), el('tbody', {}, ...body));
}

// ---------- sezioni
// riquadri in alto: valore, confronto col periodo precedente (▲▼) e mini-grafico dell'andamento.
// Un clic porta alla sezione o al filtro che spiega il numero.
function kpiDelta(cur, prev, { unit = '', dec = 0, pct = false, invert = false, than } = {}) {
  if (cur == null || prev == null) return null;
  const d = cur - prev;
  if (pct ? Math.abs(d) < 0.05 : d === 0) return el('span', { className: 'kd same', textContent: `= ${than}` });
  const good = invert ? d < 0 : d > 0;
  const rel = !pct && prev > 0 ? ` (${d > 0 ? '+' : ''}${fmtN(d / prev * 100, 0)}%)` : '';
  return el('span', { className: 'kd ' + (good ? 'up' : 'down'), title: `${than}: prima ${fmtN(prev, dec)}${unit}${rel}`,
    textContent: `${d > 0 ? '▲' : '▼'} ${d > 0 ? '+' : ''}${fmtN(d, dec)}${unit} ${than}` });
}
function kpiSpark(vals, color = '#0a84ff') {
  const pts = vals.map((v, i) => [i, v ?? 0]);
  if (pts.length < 2) return null;
  const sp = spark(pts, color, 0.5, '');
  if (sp) sp.classList.add('kpi-spark');
  return sp;
}
function goTo(id, then) {
  const box = $(id); if (!box) return;
  if (then) then();
  const sec = box.closest('section');
  sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
  sec.classList.remove('st-flash'); void sec.offsetWidth; sec.classList.add('st-flash');   // dove si è arrivati
}
function nodeFilter(f) {
  stView.nodeFilter = f;
  document.querySelectorAll('#st-nfilter button').forEach(x => { x.classList.toggle('on', x.dataset.f === f); x.setAttribute('aria-pressed', String(x.dataset.f === f)); });
  $('st-nsearch').value = ''; $('st-ntype').value = '';
  renderNodes();
}
function renderKpi(s) {
  const avail = (stats.availability || []).map(a => a.pct_7d).filter(v => v != null);
  const availPrev = (stats.availability || []).map(a => a.pct_prev_7d).filter(v => v != null);
  const avg = a => a.length ? a.reduce((x, y) => x + y, 0) / a.length : null;
  const p = s.prev || {}, days = stats.trend.days, hours = stats.trend.hours;
  const kpi = (label, value, small, delta, sp, go, goLabel, tone = '') => {
    const b = el('button', { className: 'kpi' + (tone ? ' ' + tone : ''), title: goLabel },
      el('span', { textContent: label }), el('b', { textContent: value }), small ? el('small', { textContent: small }) : null, delta, sp);
    b.setAttribute('aria-label', `${label}: ${value}. ${goLabel}`);
    b.onclick = go;
    return b;
  };
  const a7 = avg(avail), ap = avg(availPrev);
  $('st-kpi').replaceChildren(
    kpi('Nodi attivi', fmtN(s.active_24h), `ultime 24 ore · ${fmtN(s.active_7d)} in 7 giorni`, kpiDelta(s.active_24h, p.active_24h, { than: 'da ieri' }),
      kpiSpark(days.map(d => d.nodes)), () => goTo('st-nodes', () => nodeFilter('all')), 'Vai all\'elenco dei nodi'),
    kpi('Nodi conosciuti', fmtN(s.nodes), 'da quando è attivo lo storico', kpiDelta(s.nodes, p.nodes, { than: 'in 7 giorni' }),
      null, () => goTo('st-nodes', () => nodeFilter('all')), 'Vai all\'elenco dei nodi'),
    kpi('Nuovi', fmtN(s.new_7d), 'negli ultimi 7 giorni', kpiDelta(s.new_7d, p.new_7d, { than: 'sui 7 giorni prima' }),
      kpiSpark(days.map(d => d.new), '#30d158'), () => goTo('st-nodes', () => nodeFilter('new')), 'Mostra i nodi nuovi'),
    kpi('Spariti', fmtN(s.gone), `zitti da più di ${s.gone_h} ore`, null, null, () => goTo('st-nodes', () => nodeFilter('gone')), 'Mostra i nodi spariti',
      s.gone ? 'warn' : ''),
    kpi('Advert', fmtN(s.adverts_24h), 'ricevuti nelle ultime 24 ore', kpiDelta(s.adverts_24h, p.adverts_24h, { than: 'da ieri' }),
      kpiSpark(days.map(d => d.adverts)), () => goTo('st-trend'), 'Vai all\'andamento della rete'),
    kpi('Pacchetti', s.packets_24h == null ? '—' : fmtN(s.packets_24h), s.packets_24h == null ? 'il firmware non li inoltra' : 'sentiti nelle ultime 24 ore',
      kpiDelta(s.packets_24h, p.packets_24h, { than: 'da ieri' }),
      s.packets_24h == null ? null : kpiSpark(hours.map(h => h.packets)), () => goTo('st-trend'), 'Vai all\'andamento della rete'),
    kpi('Ripetitori', a7 == null ? '—' : fmtN(a7, 1) + '%', 'disponibilità media in 7 giorni',
      kpiDelta(a7 == null ? null : +a7.toFixed(1), ap == null ? null : +ap.toFixed(1), { unit: ' punti', dec: 1, pct: true, than: 'sui 7 giorni prima' }),
      null, () => goTo('st-avail'), 'Vai alla disponibilità dei ripetitori', a7 == null ? '' : a7 < 80 ? 'crit' : a7 < 95 ? 'warn' : ''),
    chKpi(kpi));
  $('st-since').textContent = s.since ? `· storico dal ${fmtDate(s.since)}` : '';
  updatedLabel();
}
// canale occupato nelle ultime 24 ore, con l'uso del limite di trasmissione della radio più carica
function chKpi(kpi) {
  const ch = stats.channel;
  if (!ch || ch.busy_24h == null) return null;
  const top = (ch.radios || []).find(r => r.use_pct != null);
  const tone = (top && top.use_pct >= 100) ? 'crit' : (ch.busy_24h >= 25 || (top && top.use_pct >= 80)) ? 'warn' : '';
  return kpi('Canale', fmtN(ch.busy_24h, 1) + '%', 'occupato nelle ultime 24 ore' + (top ? ` · ${top.name} al ${fmtN(top.use_pct)}% del limite` : ''),
    null, kpiSpark(ch.points.slice(-48).map(p => p[1]), '#64d2ff'), () => goTo('st-channel'), 'Vai all\'occupazione del canale', tone);
}
// "aggiornato X fa": con il tempo reale la scheda si aggiorna da sola e il pulsante non serve
function updatedLabel() {
  const u = $('st-updated');
  u.textContent = stats ? `aggiornato ${fmtAgo(stats.generated)}` : '';
  u.title = stats ? 'Dati calcolati alle ' + fmtHour(stats.generated) : '';
  $('st-reload').hidden = live;
}
setInterval(() => { if (document.body.classList.contains('tab-stats')) updatedLabel(); }, 30000);

function renderTrend(t) {
  const days = t.days, every = Math.ceil(days.length / 7);
  const hasPk = t.hours.some(h => h.packets), key = hasPk ? 'packets' : 'adverts';
  const items = [
    stChart('Nodi attivi al giorno', `Nodi diversi sentiti ogni giorno, ${perText()}`,
      el('div', {}, chartBox(stackChart(days, SEG, { xlab: (d, i) => (days.length - 1 - i) % every === 0 ? stDay(d.day) : null,
        tip: d => [stDay(d.day), `${fmtN(d.nodes)} nodi attivi`, `${fmtN(d.reps)} ripetitori · ${fmtN(d.others)} altri · ${fmtN(d.new)} nuovi`, `${fmtN(d.adverts)} advert`] })),
      segLegend(SEG))),
    stChart(hasPk ? 'Pacchetti all\'ora' : 'Advert all\'ora', hasPk ? 'Tutto quello che la radio ha sentito, ultime 48 ore' : 'Ultime 48 ore (i pacchetti non sono disponibili)',
      chartBox(barChart(t.hours, { value: h => h[key], xlab: (h, i) => new Date(h.hour * 1000).getHours() % 6 === 0 && i < 47 ? String(new Date(h.hour * 1000).getHours()).padStart(2, '0') : null,
        tip: h => { const e = new Date((h.hour + 3600) * 1000); return [`${dayLab(h.hour)} ${fmtHour(h.hour)}–${String(e.getHours()).padStart(2, '0')}:00`,
          hasPk ? `${fmtN(h.packets)} pacchetti` : null, `${fmtN(h.adverts)} advert`].filter(Boolean); } }))),
    stChart('Quando la rete è più trafficata', `Media per giorno della settimana e ora, ${perText()}`,
      t.heat.flat().some(v => v != null) ? heatmap(t.heat, t.heat_source === 'packets' ? 'pacchetti' : 'advert')
        : el('p', { className: 'muted', textContent: 'Ancora nessun dato.' })),
    stChart('Tipi di pacchetto', 'Ultime 24 ore',
      t.types.length ? hbars(t.types) : el('p', { className: 'muted', textContent: 'Nessun pacchetto contato: serve un firmware companion che inoltra i pacchetti ricevuti (1.7 o più recente).' })),
  ];
  $('st-trend').replaceChildren(el('div', { className: 'st-charts' }, ...items));
}

function nodeIsGone(n) { return n.last_seen < stats.generated - stats.summary.gone_h * 3600; }
// nome che apre il dettaglio del nodo
function nodeLink(n, extra = []) {
  const b = el('button', { type: 'button', className: 'st-nlink', title: 'Dettaglio del nodo · ' + n.key }, n.name || n.key.slice(0, 8), ...extra);
  b.onclick = () => openNode(n.key, n.name);
  return b;
}
function filteredNodes() {
  const q = $('st-nsearch').value.trim().toLowerCase(), type = $('st-ntype').value, f = stView.nodeFilter;
  return stats.nodes.filter(n => (!q || (n.name || '').toLowerCase().includes(q) || n.key.includes(q)) && (!type || n.type === type)
    && (f === 'all' || (f === 'new' ? n.new : nodeIsGone(n))));
}
function renderNodes() {
  const all = stats.nodes, now = stats.generated;
  const week = all.filter(n => n.last_seen >= now - 7 * 86400);
  const top = (list, val, fmt) => el('ol', {}, ...list.slice(0, 5).map(n => el('li', {}, nodeLink(n), el('span', { textContent: fmt(val(n)) }))));
  const rank = (title, list, val, fmt) => el('div', {}, el('div', { className: 'st-sub', textContent: title }),
    list.length ? top(list, val, fmt) : el('p', { className: 'muted', textContent: 'Ancora nessun dato.' }));
  $('st-rank').replaceChildren(
    rank(`Più attivi (advert in ${stats.days} giorni)`, all.filter(n => n.adverts_p).sort((a, b) => b.adverts_p - a.adverts_p), n => n.adverts_p, v => fmtN(v)),
    rank('Segnale migliore (SNR)', week.filter(n => n.snr != null).sort((a, b) => b.snr - a.snr), n => n.snr, v => fmtN(v, 1) + ' dB'),
    week.some(n => n.dist_km != null)
      ? rank('Più lontani dal gateway', week.filter(n => n.dist_km != null).sort((a, b) => b.dist_km - a.dist_km), n => n.dist_km, fmtKm)
      : rank('Più lontani (salti)', week.filter(n => n.hops != null && n.hops > 0).sort((a, b) => b.hops - a.hops), n => n.hops, v => v + (v === 1 ? ' salto' : ' salti')));

  const f = stView.nodeFilter, rows = filteredNodes();
  const hasDist = all.some(n => n.dist_km != null);
  const cols = [
    { k: 'name', t: 'Nome', cls: 'name', ascFirst: true, sortv: n => n.name || n.key,
      f: n => nodeLink(n, [n.new ? el('span', { className: 'st-tag new', textContent: 'nuovo' }) : null,
        nodeIsGone(n) ? el('span', { className: 'st-tag gone', textContent: 'sparito' }) : null]) },
    { k: 'type', t: 'Tipo', ascFirst: true },
    { k: 'last_seen', t: 'Ultimo advert', f: n => el('span', { title: fmtTs(n.last_seen), textContent: fmtAgo(n.last_seen) }) },
    { k: 'first_seen', t: 'Primo visto', f: n => fmtDate(n.first_seen) },
    { k: 'adverts_p', t: `Advert ${stats.days}g`, num: true, f: n => fmtN(n.adverts_p), title: `Advert nel periodo scelto (${perText()})` },
    { k: 'adverts', t: 'Totale', num: true, f: n => fmtN(n.adverts) },
    { k: 'hops', t: 'Salti', num: true, f: n => n.hops == null ? '—' : n.hops === 0 ? 'diretto' : String(n.hops) },
    { k: 'snr', t: 'SNR', num: true, f: n => n.snr == null ? '—' : fmtN(n.snr, 1) + ' dB' },
    { k: 'rssi', t: 'RSSI', num: true, f: n => n.rssi == null ? '—' : fmtN(n.rssi) + ' dBm' },
    hasDist ? { k: 'dist_km', t: 'Distanza', num: true, f: n => fmtKm(n.dist_km), title: 'In linea d\'aria dal gateway' } : null,
  ].filter(Boolean);
  const LIMIT = 8;   // il resto si apre col pulsante: la sezione resta corta
  const box = $('st-nodes');
  if (!rows.length) {
    box.replaceChildren(el('p', { className: 'muted', textContent: !all.length ? 'Ancora nessun nodo: lo storico si riempie man mano che il gateway sente gli advert.'
      : f === 'new' ? 'Nessun nodo nuovo negli ultimi 7 giorni.' : f === 'gone' ? 'Nessun nodo sparito.' : 'Nessun nodo corrisponde alla ricerca.' }));
    return;
  }
  const table = sortTable(cols, rows, stView.nodeSort, s => { stView.nodeSort = s; renderNodes(); }, stView.nodesAll ? Infinity : LIMIT);
  const more = rows.length > LIMIT ? el('button', { className: 'small st-more', textContent: stView.nodesAll ? 'Mostra meno' : `Mostra tutti (${rows.length})` }) : null;
  if (more) more.onclick = () => {
    stView.nodesAll = !stView.nodesAll; renderNodes();
    if (!stView.nodesAll) box.closest('section').scrollIntoView({ block: 'nearest' });   // chiudendo, non restare in fondo alla pagina
  };
  box.replaceChildren(table, more || '');
}
document.querySelectorAll('#st-nfilter button').forEach(b => b.onclick = () => { if (stats) nodeFilter(b.dataset.f); });
$('st-nsearch').oninput = () => { if (stats) renderNodes(); };
$('st-ntype').onchange = () => { if (stats) renderNodes(); };

function availColor(ok, total) {
  if (!total) return ST_COLORS.none;
  const p = ok / total;
  return p >= 1 ? ST_COLORS.good : p >= 0.5 ? ST_COLORS.warn : p > 0 ? ST_COLORS.serious : ST_COLORS.crit;
}
function renderAvailability(list) {
  const box = $('st-avail');
  if (!list.length) { box.replaceChildren(el('p', { className: 'muted', textContent: 'Nessun ripetitore configurato: aggiungili in Gestione → Rete.' })); return; }
  const pct = v => v == null ? '—' : fmtN(v, v === 100 ? 0 : 1) + '%';
  const blocks = (arr, cls, label) => el('div', { className: cls }, ...arr.map(x => {
    const i = el('i'); i.style.background = availColor(x.ok, x.total);
    bindTip(i, () => [label(x), x.total ? `${x.ok} risposte su ${x.total} richieste (${fmtN(x.ok / x.total * 100, 0)}%)` : 'nessuna richiesta']);
    return i;
  }));
  const legend = el('div', { className: 'st-legend' }, ...[['good', 'sempre'], ['warn', 'qualche risposta persa'], ['serious', 'metà o più perse'], ['crit', 'mai'], ['none', 'nessuna richiesta']]
    .flatMap(([k, t]) => { const s = el('span', { className: 'sw' }); s.style.background = ST_COLORS[k]; return [s, el('span', { textContent: t + '  ' })]; }));
  box.replaceChildren(...list.map(a => el('div', { className: 'st-rep' },
    el('div', { className: 'st-rep-head' },
      el('b', {}, a.name),
      el('span', { className: 'st-state' }, dot(a.online ? 'ok' : a.polls_30d ? 'ko' : ''),
        !a.polls_30d ? 'mai interrogato' : a.online ? 'risponde' : a.offline_since ? `non risponde da ${fmtAgo(a.offline_since).replace(' fa', '')}` : 'non risponde')),
    el('div', { className: 'st-pcts' }, el('span', {}, '24 ore ', el('strong', { textContent: pct(a.pct_24h) })),
      el('span', {}, '7 giorni ', el('strong', { textContent: pct(a.pct_7d) })), el('span', {}, '30 giorni ', el('strong', { textContent: pct(a.pct_30d) }))),
    blocks(a.days, 'st-days', x => stDay(x.day)),
    el('div', { className: 'st-axis' }, el('span', { textContent: '30 giorni fa' }), el('span', { textContent: 'oggi' })),
    blocks(a.hours, 'st-hours', x => `${fmtHour(x.hour)}–${fmtHour(x.hour + 3600)}`),
    el('div', { className: 'st-axis' }, el('span', { textContent: '48 ore fa' }), el('span', { textContent: 'adesso' })))), legend);
}

function compareCols(rows) {
  const n = (k, dec, unit = '') => r => r[k] == null ? '—' : fmtN(r[k], dec) + unit;
  return [
    { k: 'name', t: 'Nodo', cls: 'name', ascFirst: true, f: r => el('span', {}, r.name, r.kind === 'gateway' ? el('span', { className: 'st-tag', textContent: 'gateway' }) : null) },
    { k: 'online_pct', t: 'Online', num: true, worse: 'low', f: n('online_pct', 0, '%'), title: 'Risposte alle richieste di stato', unit: '%' },
    { k: 'volts', t: 'Batteria', num: true, worse: 'low', f: n('volts', 2, ' V'), unit: 'V' },
    { k: 'noise', t: 'Rumore', num: true, worse: 'high', f: n('noise', 0, ' dBm'), title: 'Rumore di fondo: più basso è meglio', unit: 'dBm' },
    { k: 'snr', t: 'SNR', num: true, worse: 'low', f: n('snr', 1, ' dB'), title: 'SNR dell\'ultimo pacchetto ricevuto', unit: 'dB' },
    { k: 'rssi', t: 'RSSI', num: true, worse: 'low', f: n('rssi', 0, ' dBm'), unit: 'dBm' },
    { k: 'rx_h', t: 'Ricevuti/h', num: true, f: n('rx_h', 0) },
    { k: 'tx_h', t: 'Inviati/h', num: true, f: n('tx_h', 0) },
    { k: 'flood_h', t: 'Flood/h', num: true, f: n('flood_h', 0) },
    { k: 'dups_pct', t: 'Duplicati', num: true, worse: 'high', f: n('dups_pct', 1, '%'), title: 'Duplicati scartati sul totale ricevuto', unit: '%' },
    { k: 'errors_h', t: 'Errori/h', num: true, worse: 'high', f: n('errors_h', 1) },
    { k: 'air_tx_pct', t: 'Airtime TX', num: true, worse: 'high', f: n('air_tx_pct', 2, '%'), title: 'Tempo in trasmissione', unit: '%' },
    { k: 'air_rx_pct', t: 'Airtime RX', num: true, f: n('air_rx_pct', 2, '%'), unit: '%' },
    { k: 'queue_max', t: 'Coda max', num: true, worse: 'high', f: n('queue_max', 0) },
    { k: 'uptime', t: 'Acceso da', num: true, f: r => fmtUp(r.uptime) },
  ].filter(c => c.k === 'name' || rows.some(r => r[c.k] != null));
}
function renderCompare(rows) {
  const box = $('st-compare');
  $('st-cmp-per').textContent = `· media ${perText()}`;
  if (!rows.length) { box.replaceChildren(el('p', { className: 'muted', textContent: `Nessun dato negli ${perText()}.` })); return; }
  const cols = compareCols(rows);
  box.replaceChildren(sortTable(cols, rows, stView.cmpSort, s => { stView.cmpSort = s; renderCompare(stats.compare); }));
}

function renderBattery(list) {
  const box = $('st-batt');
  if (!list.length) { box.replaceChildren(el('p', { className: 'muted', textContent: 'Nessun ripetitore configurato.' })); return; }
  box.replaceChildren(...list.map(b => {
    const lines = [];
    const thr = fmtN(b.threshold_v, 2) + ' V';
    if (b.slope_mv_day == null) lines.push('Pochi dati: servono almeno 12 ore di letture della batteria.');
    else if (b.trend === 'giù') {
      const when = b.days_left === 0 ? 'già sotto la soglia' : b.days_left == null ? '' : b.days_left > 365 ? `alla soglia di ${thr} tra oltre un anno`
        : `alla soglia di ${thr} tra circa ${fmtN(b.days_left, b.days_left < 3 ? 1 : 0)} giorni`;
      lines.push(el('span', {}, 'Scende di ', el('strong', { textContent: fmtN(-b.slope_mv_day, 0) + ' mV al giorno' }), when ? ' · ' + when : ''));
    } else if (b.trend === 'su') lines.push(el('span', {}, 'Sale di ', el('strong', { textContent: fmtN(b.slope_mv_day, 0) + ' mV al giorno' }), ' (in carica)'));
    else lines.push(el('span', {}, el('strong', { textContent: 'Stabile' }), ' (meno di 3 mV al giorno)'));
    if (b.solar) lines.push(`☀️ Probabilmente con pannello solare: sale e scende di ${fmtN(b.swing_mv / 1000, 2)} V al giorno; `
      + (b.trend === 'giù' ? 'di giorno non recupera tutto quello che consuma di notte.' : 'il bilancio giornaliero è in pari o positivo.'));
    else if (b.days_left === 0 && b.trend !== 'giù') lines.push(`Sotto la soglia di ${thr}.`);
    const f = b.forecast;
    let dash = null, sun = null;
    if (f && f.error) lines.push(`☀️ Previsione col meteo: ${f.error}.`);
    else if (f && f.days && f.days.length) {
      dash = f.days.filter(x => x.volts != null).map(x => [new Date(x.day + 'T18:00').getTime() / 1000, x.volts]);
      const how = f.basis === 'meteo' ? `consuma ${fmtN(-f.a_mv, 0)} mV al giorno senza sole e recupera ${fmtN(f.b_mv_kwh, 0)} mV per kWh/m² (imparato da ${f.fit_days} giorni)`
        : 'con pochi giorni di storico si usa la variazione media';
      if (f.min_v != null) lines.push(el('span', {}, '☀️ Col meteo previsto: minima ', el('strong', { textContent: fmtN(f.min_v, 2) + ' V' }),
        f.below_day ? el('span', { className: 'st-delta down', textContent: ` · sotto la soglia ${stDay(f.below_day)}` }) : '',
        f.autonomy_days != null ? ` · senza sole ~${fmtN(f.autonomy_days, 0)} giorni di autonomia` : ''));
      lines.push(el('span', { className: 'muted' }, how));
      sun = el('div', { className: 'st-sun' }, ...f.days.map(x => {
        const c = el('div', {}, el('span', { textContent: WEEKDAYS[(new Date(x.day + 'T12:00').getDay() + 6) % 7] }),
          el('b', { textContent: fmtN(x.irr_kwh, 1) }), el('small', { textContent: x.volts == null ? '' : fmtN(x.volts, 2) + ' V' }));
        bindTip(c, () => [stDay(x.day), `sole ${fmtN(x.irr_kwh, 1)} kWh/m²` + (x.sun_h != null ? ` · ${fmtN(x.sun_h, 1)} ore di sole` : ''),
          x.volts == null ? null : `batteria prevista ${fmtN(x.volts, 2)} V`].filter(Boolean));
        return c;
      }));
    }
    return el('div', { className: 'st-rep' },
      el('div', { className: 'st-rep-head' }, el('b', {}, b.name), el('span', { className: 'st-pcts' }, el('strong', { textContent: b.volts == null ? '—' : fmtN(b.volts, 2) + ' V' }))),
      ...lines.map(l => el('p', { className: 'st-batt-line' }, l)),
      chartBox(lineChart(b.points.map(([t, mv]) => [t, mv / 1000]), { color: '#30d158', fmt: v => fmtN(v, 2), thr: b.threshold_v, thrLabel: 'soglia ' + thr, label: 'Batteria ', dash })),
      sun);
  }));
}

const GRADE = { buono: ['good', '✓ buono'], attenzione: ['warn', '! da guardare'], critico: ['crit', '✕ da controllare'] };
function renderHealth(list) {
  const box = $('st-health');
  if (!list || !list.length) { box.replaceChildren(el('p', { className: 'muted', textContent: 'Nessun ripetitore configurato: aggiungili in Gestione → Rete.' })); return; }
  box.replaceChildren(...list.map(h => {
    const [cls, label] = GRADE[h.grade] || ['none', 'nessun dato'];
    const bar = el('div', { className: 'track' }, el('div', { className: 'fill' }));
    bar.firstChild.style.width = (h.score || 0) + '%'; bar.firstChild.style.background = ST_COLORS[cls];
    const parts = el('div', { className: 'st-hparts' }, ...h.parts.map(p => {
      const c = el('span', {}, el('b', { textContent: p.label }), ' ', String(p.score));
      bindTip(c, () => [p.label, p.value || '', `${p.score}/100`]);
      return c;
    }));
    return el('div', { className: 'st-rep st-health' },
      el('div', { className: 'st-rep-head' }, el('b', {}, h.name),
        el('span', { className: 'st-state' }, el('strong', { textContent: h.score == null ? '—' : `${h.score}/100` }), ' ',
          el('span', { className: 'st-tag ' + cls, textContent: label }))),
      bar, parts,
      h.issues.length ? el('ul', { className: 'st-issues' }, ...h.issues.map(i => el('li', { textContent: i }))) : null);
  }));
}

function renderTopology(t) {
  const box = $('st-topo');
  if (!t) { box.replaceChildren(el('p', { className: 'muted', textContent: 'Non disponibile.' })); return; }
  const out = [el('p', { className: 'st-batt-line' }, `Collegamenti noti: ${fmtN(t.links)} tra ${fmtN(t.nodes)} nodi raggiungibili (${fmtN(t.relays)} ripetitori).`)];
  if (!t.critical.length) out.push(el('p', { className: 'st-batt-line' }, el('strong', { textContent: '✓ Nessun punto critico' }),
    t.links ? ': ogni nodo noto ha almeno due strade verso il gateway, oppure ci arriva direttamente.' : ': ancora pochi collegamenti noti (vicini dei ripetitori e percorsi della rubrica).'));
  // pochi punti critici alla volta: il riquadro resta alto più o meno come quello dei collegamenti accanto
  const TOPO_LIMIT = 4, crit = stView.topoAll ? t.critical : t.critical.slice(0, TOPO_LIMIT);
  if (t.critical.length) out.push(...crit.map(c => el('div', { className: 'st-rep' },
    el('div', { className: 'st-rep-head' }, el('b', {}, c.name),
      el('span', { className: 'st-state' }, el('strong', { textContent: `${c.isolates_n} nod${c.isolates_n === 1 ? 'o' : 'i'}` }), ' resterebbero isolati')),
    el('p', { className: 'st-batt-line muted' }, c.isolates.slice(0, 20).join(', ') + (c.isolates.length > 20 ? ` e altri ${c.isolates.length - 20}` : '')),
    c.routes_n ? el('p', { className: 'st-batt-line' }, `${c.routes_n} percorsi della rubrica passano da qui`) : null)));
  if (t.critical.length > TOPO_LIMIT) {
    const more = el('button', { className: 'small st-more', textContent: stView.topoAll ? 'Mostra meno' : `Mostra tutti (${t.critical.length})` });
    more.onclick = () => { stView.topoAll = !stView.topoAll; renderTopology(t); };
    out.push(more);
  }
  if (t.busiest && t.busiest.length) out.push(el('p', { className: 'st-batt-line' }, 'Ripetitori più usati nei percorsi: ',
    t.busiest.map(b => `${b.name} (${b.routes})`).join(', ')));
  if (t.ambiguous && t.ambiguous.length) out.push(el('p', { className: 'note warn' },
    `Prefissi condivisi da più ripetitori (percorsi ambigui): ${t.ambiguous.join(', ')}`));
  box.replaceChildren(...out);
}

function renderLinks(list) {
  const box = $('st-links');
  if (!list.length) {
    box.replaceChildren(el('p', { className: 'muted', textContent: 'Ancora nessun dato: i vicini dei ripetitori si leggono ogni 6 ore (o da Gestione → Rete → Aggiorna mappa della rete) e il segnale dei nodi sentiti direttamente arriva con i loro advert.' }));
    return;
  }
  const LIMIT = 6, shown = stView.linksAll ? list : list.slice(0, LIMIT);
  const rows = shown.map(l => {
    const d = l.delta;
    const delta = d == null ? el('span', { textContent: 'nessun confronto (serve una settimana di dati)' })
      : el('span', { className: 'st-delta ' + (d <= -1 ? 'down' : d >= 1 ? 'up' : ''),
        textContent: (d <= -1 ? '▼ ' : d >= 1 ? '▲ ' : '= ') + fmtN(Math.abs(d), 1) + ' dB rispetto alla settimana prima' });
    const sp = spark(l.points, '#0a84ff', 0.5, `SNR ${fmtN(l.min, 1)} – ${fmtN(l.max, 1)} dB in 30 giorni`);
    const row = el('div', { className: 'st-link' },
      el('div', { className: 't', title: `${l.from} sente ${l.to}` }, `${l.from} → ${l.to}`, l.kind === 'gateway' ? el('span', { className: 'st-tag', textContent: 'diretto' }) : null),
      el('div', { className: 'm' }, `ora ${fmtN(l.last, 1)} dB · media 7g ${l.avg_7d == null ? '—' : fmtN(l.avg_7d, 1) + ' dB'}`, el('br'), delta),
      sp);
    bindTip(row, () => [`${l.from} sente ${l.to}`, `ultimo SNR ${fmtN(l.last, 1)} dB (${fmtAgo(l.last_ts)})`, `min ${fmtN(l.min, 1)} · max ${fmtN(l.max, 1)} dB in 30 giorni`, `${l.samples} letture`]);
    return row;
  });
  const more = list.length > LIMIT ? el('button', { className: 'small st-more', textContent: stView.linksAll ? 'Mostra meno' : `Mostra tutti (${list.length})` }) : null;
  if (more) more.onclick = () => { stView.linksAll = !stView.linksAll; renderLinks(stats.links); };
  box.replaceChildren(...rows, more || '');
}


// ---------- occupazione del canale e limite di trasmissione
const useTone = u => u == null ? 'none' : u >= 100 ? 'crit' : u >= 80 ? 'serious' : u >= 50 ? 'warn' : 'good';
const kv = (label, value, small, tone = '') => el('div', { className: 'st-kv-i' + (tone ? ' ' + tone : '') }, el('span', { textContent: label }),
  el('b', { textContent: value }), small ? el('small', { textContent: small }) : null);
function renderChannel(ch) {
  const box = $('st-channel');
  $('st-ch-per').textContent = `· ${perText()}`;
  if (!ch || (!ch.points.length && !ch.radios.length)) {
    box.replaceChildren(el('p', { className: 'muted', textContent: 'Ancora nessun dato: l\'occupazione del canale si ricava dalle statistiche della radio del gateway e dei ripetitori configurati, lette a ogni giro dei ripetitori (serve qualche ora).' }));
    return;
  }
  const bucket = ch.bucket_s === 3600 ? 'all\'ora' : 'ogni 6 ore';
  const pk = ch.peak;
  const tiles = el('div', { className: 'st-kv' },
    kv('Occupato 24 ore', ch.busy_24h == null ? '—' : fmtN(ch.busy_24h, 1) + '%', 'ricezione + trasmissione del gateway', ch.busy_24h >= 25 ? 'warn' : ''),
    kv('Media del periodo', ch.busy_pct == null ? '—' : fmtN(ch.busy_pct, 1) + '%', perText()),
    kv('Ora peggiore', pk ? fmtN(pk.busy_pct, 1) + '%' : '—', pk ? `${WEEKDAYS_FULL[(new Date(pk.ts * 1000).getDay() + 6) % 7]} ${dayLab(pk.ts)} ${fmtHour(pk.ts)}` : ''),
    kv('Duplicati', ch.dups_pct == null ? '—' : fmtN(ch.dups_pct, 0) + '%', 'scartati dai ripetitori'),
    kv('Limite di trasmissione', ch.limit_pct == null ? 'nessuno' : fmtN(ch.limit_pct, ch.limit_pct < 1 ? 1 : 0) + '%', ch.band || (ch.freq ? `${fmtN(ch.freq, 3)} MHz` : 'frequenza sconosciuta')));
  const chart = ch.points.length >= 2 ? stChart('Canale occupato nel tempo', `Media ${bucket}: in blu ricezione + trasmissione, in arancione la sola trasmissione del gateway`,
    chartBox(lineChart(ch.points.map(p => [p[0], p[1]]), { color: '#0a84ff', fmt: v => fmtN(v, 1) + '%', label: 'Occupato ', floor: 0,
      more: [{ pts: ch.points.map(p => [p[0], p[2]]), color: '#ff9f0a', label: 'Gateway trasmette ' }] }))) : null;
  const radios = ch.radios.length ? stChart('Trasmissione di ogni radio', ch.limit_pct ? `Barra: ora peggiore rispetto al limite del ${fmtN(ch.limit_pct, ch.limit_pct < 1 ? 1 : 0)}%` : 'Nessun limite di tempo per questa frequenza',
    el('div', { className: 'st-radios' }, ...ch.radios.map(r => {
      const tone = useTone(r.use_pct), fill = el('div', { className: 'fill' });
      fill.style.width = Math.min(100, r.use_pct || 0) + '%'; fill.style.background = ST_COLORS[tone];
      const row = el('div', { className: 'st-radio' },
        el('span', { className: 'n' }, r.name, r.kind === 'gateway' ? el('span', { className: 'st-tag', textContent: 'gateway' }) : null),
        el('div', { className: 'track' }, fill),
        el('span', { className: 'v', textContent: r.use_pct == null ? fmtN(r.tx_peak_pct, 2) + '%' : `${fmtN(r.use_pct)}% del limite` }));
      bindTip(row, () => [r.name, `trasmette in media il ${fmtN(r.tx_pct, 2)}% del tempo`,
        `ora peggiore ${fmtN(r.tx_peak_pct, 2)}% (${dayLab(r.tx_peak_ts)} ${fmtHour(r.tx_peak_ts)})`,
        r.use_pct == null ? null : `${fmtN(r.use_pct)}% del limite del ${fmtN(ch.limit_pct, ch.limit_pct < 1 ? 1 : 0)}%`].filter(Boolean));
      return row;
    }))) : null;
  box.replaceChildren(tiles, el('div', { className: 'st-charts' }, chart, radios));
}

// ---------- distanze
function renderDistances(d) {
  const box = $('st-dist');
  $('st-dist-per').textContent = `· ${perText()}`;
  if (!d || !d.links.length) {
    box.replaceChildren(el('p', { className: 'muted', textContent: !d || !d.gateway
      ? 'Serve la posizione del gateway (Gestione → Rete → Gateway) e quella dei nodi (advert con la posizione o rubrica).'
      : `Nessun collegamento con la posizione di entrambi i capi negli ${perText()}.` }));
    return;
  }
  const lg = d.longest, ld = d.longest_direct;
  const line = (label, x) => x ? el('p', { className: 'st-batt-line' }, label, el('strong', { textContent: `${x.a} ↔ ${x.b} ${fmtKm(x.km)}` }),
    x.snr != null ? ` · SNR ${fmtN(x.snr, 1)} dB` : '') : null;
  const sc = d.links.filter(x => x.snr != null).map(x => ({ x: x.km, y: x.snr, color: KIND[x.kind][0],
    tip: [`${x.a} ↔ ${x.b}`, `${fmtKm(x.km)} · SNR ${fmtN(x.snr, 1)} dB`, KIND[x.kind][1]] }));
  const legend = el('div', { className: 'st-legend' }, ...Object.entries(KIND).flatMap(([, [c, t]]) => {
    const sw = el('span', { className: 'sw' }); sw.style.background = c; return [sw, el('span', { textContent: t + '  ' })];
  }));
  const LIMIT = 8;
  const cols = [
    { k: 'a', t: 'Da', cls: 'name', ascFirst: true }, { k: 'b', t: 'A', cls: 'name', ascFirst: true },
    { k: 'kind', t: 'Fonte', ascFirst: true, f: x => KIND[x.kind][1] },
    { k: 'km', t: 'Distanza', num: true, f: x => fmtKm(x.km) },
    { k: 'snr', t: 'SNR', num: true, f: x => x.snr == null ? '—' : fmtN(x.snr, 1) + ' dB' },
    { k: 'packets', t: 'Pacchetti', num: true, f: x => x.packets == null ? '—' : fmtN(x.packets), title: 'Pacchetti in cui si è visto questo tratto' },
  ];
  const table = sortTable(cols, d.links, stView.distSort, s => { stView.distSort = s; renderDistances(stats.distances); }, stView.distAll ? Infinity : LIMIT);
  const more = d.links.length > LIMIT ? el('button', { className: 'small st-more', textContent: stView.distAll ? 'Mostra meno' : `Mostra tutti (${d.links.length})` }) : null;
  if (more) more.onclick = () => { stView.distAll = !stView.distAll; renderDistances(stats.distances); };
  box.replaceChildren(line('Collegamento più lungo: ', lg) || '', ld && (ld.a !== lg.a || ld.b !== lg.b) ? line('Più lungo sentito direttamente dal gateway: ', ld) : '',
    el('div', { className: 'st-charts' },
      stChart('Distanza e segnale', 'Ogni punto è un collegamento: in verticale l\'SNR, in orizzontale la distanza. In basso a sinistra quelli corti ma deboli, da controllare',
        el('div', {}, chartBox(scatter(sc, { fmtX: fmtKm, fmtY: v => fmtN(v, 0) + ' dB', xLabel: 'distanza' })), legend)),
      el('div', { className: 'st-chart' }, el('h3', { textContent: 'Collegamenti' }), el('div', { className: 'st-table-wrap' }, table), more)));
}

// ---------- dettaglio di un nodo (finestra)
const dlgNode = $('dlg-node');
let nodeKey = null, nodeData = null;
$('nd-close').onclick = () => dlgNode.close();
dlgNode.addEventListener('click', e => { if (e.target === dlgNode) dlgNode.close(); });   // clic fuori dalla finestra
dlgNode.addEventListener('close', () => { nodeKey = null; hideTip(); });
async function openNode(key, name) {
  nodeKey = key; nodeData = null;
  $('nd-title').textContent = name || key.slice(0, 8);
  $('nd-body').replaceChildren(el('p', { className: 'muted', textContent: 'Caricamento…' }));
  if (!dlgNode.open) dlgNode.showModal();
  try {
    const d = await api(`/api/stats/node/${key}?days=${stats ? stats.days : 30}`);
    if (nodeKey !== key) return;
    nodeData = d; renderNode(d);
  } catch (e) {
    if (nodeKey === key) $('nd-body').replaceChildren(el('p', { className: 'muted', textContent: 'Non disponibile: ' + e.message }));
  }
}
function renderNode(d) {
  $('nd-title').textContent = d.name || d.key.slice(0, 8);
  const gone = stats && d.last_seen < d.generated - stats.summary.gone_h * 3600;
  const head = el('p', { className: 'nd-sub' }, el('span', { textContent: d.type || 'tipo sconosciuto' }),
    el('span', { className: 'mono', textContent: d.key.slice(0, 16) + '…', title: d.key }),
    gone ? el('span', { className: 'st-tag gone', textContent: 'sparito' }) : null,
    d.favorite ? el('span', { className: 'st-tag', textContent: '★ preferito' }) : d.in_contacts ? el('span', { className: 'st-tag', textContent: 'in rubrica' }) : null,
    d.lat != null && d.lon != null ? el('a', { href: mapsUrl(d.lat, d.lon), target: '_blank', rel: 'noopener', textContent: 'Apri la posizione' }) : null);
  const tiles = el('div', { className: 'st-kv' },
    kv('Ultimo advert', fmtAgo(d.last_seen), fmtDate(d.last_seen)),
    kv('Primo visto', fmtDate(d.first_seen), `${fmtN(d.adverts)} advert in tutto`),
    kv(`Advert in ${d.days} giorni`, fmtN(d.adverts_p), d.gap_median_s ? `uno ogni ${fmtDur(d.gap_median_s)} di solito` : ''),
    kv('Segnale', d.snr_avg == null ? '—' : fmtN(d.snr_avg, 1) + ' dB', d.snr_min == null ? 'SNR medio' : `SNR medio · da ${fmtN(d.snr_min, 1)} a ${fmtN(d.snr_max, 1)}`),
    kv('Salti', d.hops == null ? '—' : d.hops === 0 ? 'diretto' : String(d.hops), 'all\'ultimo advert'),
    kv('Distanza', fmtKm(d.dist_km), d.dist_km == null ? 'posizione sconosciuta' : 'dal gateway, in linea d\'aria'),
    kv('Silenzio più lungo', d.silence ? fmtDur(d.silence.secs) : '—', d.silence ? (d.silence.to ? `dal ${dayLab(d.silence.from)} al ${dayLab(d.silence.to)}` : 'ancora in corso') : '',
      d.silence && !d.silence.to && gone ? 'warn' : ''));
  const pts = d.points.filter(p => p[1] != null).map(p => [p[0], p[1]]);
  const rssi = d.points.filter(p => p[2] != null).map(p => [p[0], p[2]]);
  const every = Math.ceil(d.per_day.length / 7);
  const charts = [
    stChart('Segnale (SNR) nel tempo', 'Ogni advert sentito dal gateway (ultimo tratto)',
      chartBox(lineChart(pts, { color: '#0a84ff', fmt: v => fmtN(v, 1) + ' dB', label: 'SNR ' }))),
    rssi.length >= 2 ? stChart('RSSI nel tempo', 'Potenza ricevuta', chartBox(lineChart(rssi, { color: '#64d2ff', fmt: v => fmtN(v, 0) + ' dBm', label: 'RSSI ' }))) : null,
    stChart('Advert al giorno', `Ultimi ${d.days} giorni`,
      chartBox(barChart(d.per_day, { value: x => x.n, xlab: (x, i) => (d.per_day.length - 1 - i) % every === 0 ? stDay(x.day) : null, tip: x => [stDay(x.day), `${fmtN(x.n)} advert`] }))),
    stChart('Ore del giorno', 'Quando si sente: advert per ora del giorno',
      chartBox(barChart(d.hours.map((n, h) => ({ h, n })), { value: x => x.n, xlab: x => x.h % 6 === 0 ? String(x.h).padStart(2, '0') : null,
        tip: x => [`${String(x.h).padStart(2, '0')}:00–${String(x.h + 1).padStart(2, '0')}:00`, `${fmtN(x.n)} advert`] }))),
    d.hops_hist.length ? stChart('Salti fino al gateway', 'Quante volte è arrivato con quel numero di salti',
      hbars(d.hops_hist.map(x => ({ label: x.hops === 0 ? 'diretto' : `${x.hops} salt${x.hops === 1 ? 'o' : 'i'}`, n: x.n })), 'advert')) : null,
  ];
  const people = [];
  if (d.heard.length) people.push(stChart(d.type === 'ripetitore' ? 'Collegamenti nei pacchetti' : 'Chi lo ritrasmette',
    d.type === 'ripetitore' ? 'Nodi prima o dopo di lui nei percorsi dei pacchetti' : 'Primo ripetitore (o il gateway) che ha sentito i suoi pacchetti',
    el('div', {}, hbars(d.heard.map(h => ({ label: h.name, n: h.packets })), 'pacchetti'),
      d.heard_ambiguous ? el('p', { className: 'note warn', textContent: 'Il suo prefisso è condiviso con un altro ripetitore: alcuni tratti potrebbero essere dell\'altro.' }) : null)));
  if (d.neighbours.length) people.push(stChart('Vicini', 'Dalle letture dei vicini dei ripetitori configurati',
    el('ul', { className: 'nd-list' }, ...d.neighbours.map(n => el('li', {}, el('b', { textContent: n.dir === 'sente' ? `sente ${n.name}` : `${n.name} lo sente` }),
      el('span', { textContent: n.snr == null ? '' : ` · SNR ${fmtN(n.snr, 1)} dB` }))))));
  if (d.route && d.route.length) people.push(stChart('Percorso dalla rubrica', 'Ripetitori usati dal gateway per raggiungerlo',
    el('p', { className: 'mono', textContent: ['gateway', ...d.route, d.name || 'nodo'].join(' → ') })));
  const csv = el('button', { type: 'button', className: 'small', textContent: 'Scarica gli advert (CSV)' });
  csv.onclick = () => downloadCsv(`nodo-${(d.name || d.key.slice(0, 8)).replace(/[^\w-]+/g, '_')}`,
    ['Ora', 'SNR (dB)', 'RSSI (dBm)', 'Salti'], d.points.map(p => [csvTs(p[0]), p[1], p[2], p[3]]));
  $('nd-body').replaceChildren(head, tiles, el('div', { className: 'st-charts' }, ...charts), people.length ? el('div', { className: 'st-charts' }, ...people) : '',
    el('div', { className: 'nd-foot' }, csv, el('span', { className: 'muted', textContent: d.points.length < d.adverts_p ? 'Nel grafico una parte dei punti, nel CSV gli stessi.' : '' })));
  requestAnimationFrame(drawCharts);
}

// ---------- esportazione CSV (si apre con Excel: separatore ; e virgola per i decimali)
const csvTs = ts => { if (!ts) return ''; const d = new Date(ts * 1000), p = n => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`; };
function csvCell(v) {
  if (v == null) return '';
  if (typeof v === 'number') return String(v).replace('.', ',');
  if (typeof v === 'boolean') return v ? 'sì' : 'no';
  const t = String(v);
  return /[";\r\n]/.test(t) || /^[=+\-@]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t;   // niente formule aperte da Excel
}
function downloadCsv(name, head, rows) {
  const txt = '﻿' + [head, ...rows].map(r => r.map(csvCell).join(';')).join('\r\n');
  const a = el('a', { href: URL.createObjectURL(new Blob([txt], { type: 'text/csv;charset=utf-8' })), download: `meshwatch-${name}-${csvTs(Date.now() / 1000).slice(0, 10)}.csv` });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
const CSV = {
  nodes: () => downloadCsv('nodi', ['Nome', 'Chiave', 'Tipo', 'Primo visto', 'Ultimo advert', `Advert in ${stats.days} giorni`, 'Advert in 7 giorni', 'Advert totali',
    'Salti', 'SNR (dB)', 'RSSI (dBm)', 'Distanza dal gateway (km)', 'Latitudine', 'Longitudine', 'Nuovo', 'Sparito'],
  filteredNodes().map(n => [n.name, n.key, n.type, csvTs(n.first_seen), csvTs(n.last_seen), n.adverts_p, n.adverts_7d, n.adverts, n.hops, n.snr, n.rssi,
    n.dist_km, n.lat, n.lon, !!n.new, nodeIsGone(n)])),
  avail: () => downloadCsv('disponibilita', ['Ripetitore', 'Giorno', 'Risposte', 'Richieste', 'Disponibilità (%)'],
    stats.availability.flatMap(a => a.days.map(x => [a.name, x.day, x.ok, x.total, x.total ? Math.round(x.ok / x.total * 1000) / 10 : null]))),
  compare: () => { const cols = compareCols(stats.compare); downloadCsv(`confronto-${stats.days}g`, cols.map(c => c.t + (c.unit ? ` (${c.unit})` : '')),
    stats.compare.map(r => cols.map(c => c.k === 'uptime' ? (r.uptime == null ? null : Math.round(r.uptime / 3600)) : r[c.k]))); },
  channel: () => { const ch = stats.channel || { points: [], radios: [] };
    downloadCsv(`canale-${stats.days}g`, ['Inizio', 'Canale occupato (%)', 'Gateway trasmette (%)'], [
      ...ch.points.map(p => [csvTs(p[0]), p[1], p[2]]), [],
      ['Radio', 'Trasmissione media (%)', 'Ora peggiore (%)', 'Ora peggiore', 'Uso del limite (%)', 'Limite (%)'],
      ...ch.radios.map(r => [r.name, r.tx_pct, r.tx_peak_pct, csvTs(r.tx_peak_ts), r.use_pct, ch.limit_pct])]); },
  dist: () => downloadCsv(`distanze-${stats.days}g`, ['Da', 'A', 'Fonte', 'Distanza (km)', 'SNR (dB)', 'Pacchetti'],
    ((stats.distances || {}).links || []).map(x => [x.a, x.b, KIND[x.kind][1], x.km, x.snr, x.packets])),
};
document.querySelectorAll('.st-csv').forEach(b => b.onclick = () => { if (stats) CSV[b.dataset.csv](); });

// ---------- da controllare: i problemi di tutte le sezioni in un posto solo, i più gravi per primi.
// Ogni voce porta alla sezione che la spiega.
const LEVEL = { crit: 0, warn: 1, info: 2 };
function renderAttention() {
  const out = [], seen = new Set();
  const add = (level, who, text, go, then) => out.push({ level, who, text, go, then });
  for (const a of stats.availability || []) {
    if (a.polls_30d && !a.online) {
      seen.add(a.name);
      add('crit', a.name, a.offline_since ? `non risponde da ${fmtAgo(a.offline_since).replace(' fa', '')}` : 'non risponde', 'st-avail');
    }
  }
  for (const h of stats.health || []) {
    if (seen.has(h.name) || !['critico', 'attenzione'].includes(h.grade)) continue;
    add(h.grade === 'critico' ? 'crit' : 'warn', h.name, `salute ${h.score}/100` + (h.issues && h.issues.length ? ` · ${h.issues[0]}` : ''), 'st-health');
  }
  for (const b of stats.battery || []) {
    const f = b.forecast;
    if (b.days_left === 0) add('crit', b.name, `batteria sotto la soglia (${fmtN(b.volts, 2)} V)`, 'st-batt');
    else if (b.trend === 'giù' && b.days_left != null && b.days_left <= 7)
      add(b.days_left <= 2 ? 'crit' : 'warn', b.name, `batteria alla soglia tra circa ${fmtN(b.days_left, b.days_left < 3 ? 1 : 0)} giorni`, 'st-batt');
    else if (f && f.below_day) add('warn', b.name, `col meteo previsto la batteria scende sotto la soglia ${stDay(f.below_day)}`, 'st-batt');
  }
  for (const l of stats.links || []) {
    if (l.delta != null && l.delta <= -3) add('warn', `${l.from} → ${l.to}`, `segnale peggiorato di ${fmtN(-l.delta, 1)} dB rispetto alla settimana prima`, 'st-links');
  }
  const ch = stats.channel;
  if (ch) {
    for (const r of ch.radios || []) {
      if (r.use_pct != null && r.use_pct >= 80) add(r.use_pct >= 100 ? 'crit' : 'warn', r.name,
        `trasmette il ${fmtN(r.tx_peak_pct, 1)}% del tempo nell'ora peggiore: ${r.use_pct >= 100 ? 'oltre' : 'vicino al'} limite del ${fmtN(ch.limit_pct, ch.limit_pct < 1 ? 1 : 0)}%`, 'st-channel');
    }
    if (ch.busy_24h != null && ch.busy_24h >= 25) add('warn', 'Canale', `occupato al ${fmtN(ch.busy_24h, 0)}% nelle ultime 24 ore: i pacchetti rischiano di scontrarsi`, 'st-channel');
  }
  const crit = (stats.topology && stats.topology.critical) || [];
  if (crit.length) add('info', crit.length === 1 ? crit[0].name : `${crit.length} ripetitori`,
    crit.length === 1 ? `se si spegne, ${crit[0].isolates_n} nod${crit[0].isolates_n === 1 ? 'o resta isolato' : 'i restano isolati'}`
      : `sono l'unica strada verso il gateway per altri nodi (${crit.map(c => c.name).slice(0, 4).join(', ')}${crit.length > 4 ? '…' : ''})`, 'st-topo');
  const s = stats.summary;
  if (s.gone) add('info', `${fmtN(s.gone)} nod${s.gone === 1 ? 'o' : 'i'}`, `non si sent${s.gone === 1 ? 'e' : 'ono'} da più di ${s.gone_h} ore`, 'st-nodes', () => nodeFilter('gone'));
  out.sort((a, b) => LEVEL[a.level] - LEVEL[b.level]);
  const box = $('st-attn'), card = $('st-attn-card');
  card.classList.toggle('ok', !out.length);
  if (!out.length) {
    box.replaceChildren(el('p', { className: 'st-allok' }, el('span', { className: 'st-ico good', textContent: '✓', ariaHidden: 'true' }),
      el('span', {}, el('strong', { textContent: 'Tutto in ordine. ' }), (stats.availability || []).length
        ? 'I ripetitori rispondono, batterie e collegamenti sono nella norma.' : 'Nessun problema tra i dati disponibili.')));
    return;
  }
  const ICO = { crit: '✕', warn: '!', info: 'i' }, WORD = { crit: 'Grave', warn: 'Da guardare', info: 'Da sapere' };
  box.replaceChildren(el('ul', { className: 'st-attn' }, ...out.map(i => {
    const b = el('button', { className: 'st-attn-i ' + i.level },
      el('span', { className: 'st-ico ' + i.level, textContent: ICO[i.level], title: WORD[i.level] }),
      el('span', { className: 'w' }, el('b', { textContent: i.who }), ' ', i.text),
      el('span', { className: 'go', textContent: '›', ariaHidden: 'true' }));
    b.setAttribute('aria-label', `${WORD[i.level]}: ${i.who}, ${i.text}. Vai al dettaglio`);
    b.onclick = () => goTo(i.go, i.then);
    return el('li', {}, b);
  })));
}

// ---------- navigazione tra le parti: evidenzia quella sullo schermo
const stScroll = $('stats-scroll'), stBar = document.querySelector('.st-bar');
const navLinks = [...document.querySelectorAll('#st-nav a')];
function navSync() {
  const top = stBar.getBoundingClientRect().bottom + 40;
  let cur = navLinks[0];
  for (const a of navLinks) { const g = $(a.hash.slice(1)); if (g && g.getBoundingClientRect().top <= top) cur = a; }
  // in fondo alla pagina l'ultima parte può non arrivare in alto: vale l'ultima visibile
  if (stScroll.scrollTop + stScroll.clientHeight >= stScroll.scrollHeight - 4) cur = navLinks.at(-1);
  navLinks.forEach(a => { a.classList.toggle('on', a === cur); a.toggleAttribute('aria-current', a === cur); });
}
stScroll.addEventListener('scroll', () => requestAnimationFrame(navSync), { passive: true });
navLinks.forEach(a => a.onclick = e => {
  e.preventDefault();
  const g = $(a.hash.slice(1));
  if (a === navLinks[0]) stScroll.scrollTo({ top: 0, behavior: 'smooth' });
  else g.scrollIntoView({ behavior: 'smooth', block: 'start' });
});
// la barra in alto resta ferma: le sezioni raggiunte con un clic si fermano sotto di lei
new ResizeObserver(() => $('view-stats').style.setProperty('--st-bar-h', stBar.offsetHeight + 'px')).observe(stBar);

function renderStats() {
  if (!stats) return;
  renderKpi(stats.summary);
  renderAttention();
  renderTrend(stats.trend);
  renderNodes();
  renderAvailability(stats.availability);
  renderHealth(stats.health);
  renderTopology(stats.topology);
  renderCompare(stats.compare);
  renderBattery(stats.battery);
  renderLinks(stats.links);
  renderChannel(stats.channel);
  renderDistances(stats.distances);
  requestAnimationFrame(() => { drawCharts(); navSync(); });
}

export async function loadStats() {
  if (statsBusy) return;
  statsBusy = true; setBusy($('st-reload'), true);
  try {
    stats = await api('/api/stats?days=' + $('st-days').value);
    statsAt = Date.now();
    renderStats();
  } catch (e) { if (e.message !== 'login') toast('Statistiche: ' + e.message, true); }
  finally { statsBusy = false; setBusy($('st-reload'), false); }
}
// con la scheda aperta si aggiorna quando arrivano dati nuovi (al massimo ogni 30 secondi)
export function statsSoon() {
  if (!document.body.classList.contains('tab-stats')) return;
  updatedLabel();
  clearTimeout(statsTimer);
  statsTimer = setTimeout(loadStats, Math.max(1000, 30000 - (Date.now() - statsAt)));
}
$('st-reload').onclick = loadStats;
$('st-days').onchange = () => {
  try { localStorage.setItem('st-days', $('st-days').value); } catch (e) { /* senza localStorage */ }
  stView.nodesAll = stView.distAll = false;
  loadStats().then(() => { if (dlgNode.open && nodeKey) openNode(nodeKey); });
};

// ---------- Gestione → Telegram → Avvisi nodi
export async function loadNodeAlerts() {
  let a; try { a = await api('/api/alerts/nodes'); } catch (e) { return; }
  const f = $('form-nodes-alert');
  f.new.checked = a.new; f.gone.value = a.gone; f.gone_h.value = a.gone_h;
  f.gone_h.disabled = a.gone === 'off';
}
$('form-nodes-alert').gone.onchange = e => { e.target.form.gone_h.disabled = e.target.value === 'off'; };
$('form-nodes-alert').onsubmit = e => {
  e.preventDefault(); const f = e.target;
  action(f.querySelector('.primary'), () => put('/api/alerts/nodes', { new: f.new.checked, gone: f.gone.value, gone_h: +f.gone_h.value || 72 }),
    'Impostazioni salvate').then(loadNodeAlerts);
};
