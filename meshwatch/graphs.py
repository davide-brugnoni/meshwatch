"""Grafici come immagine per Telegram: /grafico e grafico sotto gli avvisi.

Ogni funzione legge il database e ritorna (titolo, png) oppure (titolo, None) senza Pillow
o senza dati. Le immagini si disegnano in un thread (sono lente sul Raspberry): qui non si
usa la radio, la rubrica arriva già letta.
"""
import time
from datetime import datetime

from . import charts
from .core import sensor_info

DAY = 86400
C = charts.SERIES     # blu, arancione, acqua, giallo, viola, rosa: sempre in quest'ordine


def period_text(days):
    return "ultime 24 ore" if days == 1 else "ultime 48 ore" if days == 2 else f"ultimi {days} giorni"


def _thin(pts, n=600):
    if len(pts) <= n:
        return pts
    step = len(pts) / n
    return [pts[int(i * step)] for i in range(n - 1)] + [pts[-1]]


def rates(hist, key, scale=3600):
    """Contatore che cresce → velocità tra due letture, al centro dell'intervallo."""
    return _rates_get(hist, lambda h: h.get(key), scale)


def _sum_key(*keys):
    def get(h):
        v = [h.get(k) for k in keys]
        return None if any(x is None for x in v) else sum(v)
    return get


def _bucket(points, size, how="sum"):
    """Punti raggruppati in colonne di size secondi (ora o giorno locale)."""
    out = {}
    for ts, v in points:
        if size >= DAY:
            k = datetime.fromtimestamp(ts).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        else:
            k = ts - ts % size
        out.setdefault(int(k), []).append(v)
    agg = (lambda v: sum(v)) if how == "sum" else (lambda v: sum(v) / len(v))
    return sorted((k, agg(v)) for k, v in out.items())


def _v(x, dec=2):
    return charts.fmt_num(x, dec)


# ---------------------------------------------------------------- ripetitori
def repeater_panels(core, name, days, now, panels=("bat", "noise", "snr", "traffic"), forecast=None):
    db = core.db
    since = now - days * DAY
    hist = db.repeater_history(name, since)
    thr = core.cfg.get("repeater_low_battery_v") or 3.4
    out = []
    t1 = now
    if "bat" in panels:
        pts = [(h["ts"], h["bat_mv"] / 1000) for h in hist if h.get("bat_mv")]
        series = [{"name": "Batteria", "color": C[0], "points": _thin(pts), "mark_last": True}]
        note = f"ora {_v(pts[-1][1])} V" if pts else None
        if forecast and not forecast.get("error") and forecast.get("days") and pts:
            fpts = [(pts[-1][0], pts[-1][1])]
            for x in forecast["days"]:
                if x.get("volts") is None:
                    continue
                ts = datetime.fromisoformat(x["day"]).replace(hour=18).timestamp()
                if ts > fpts[-1][0]:
                    fpts.append((ts, x["volts"]))
            if len(fpts) > 1:
                series.append({"name": "Previsione col meteo", "color": C[1], "points": fpts, "dashed": True,
                               "gap_s": 10 * DAY})
                t1 = max(t1, fpts[-1][0] + 6 * 3600)
                if forecast.get("min_v") is not None:
                    note = (note + " · " if note else "") + f"minima prevista {_v(forecast['min_v'])} V"
        out.append({"title": "Batteria", "unit": "V", "series": series, "threshold": (thr, f"soglia {_v(thr)} V"),
                    "note": note})
    if "sun" in panels and forecast and forecast.get("days"):
        bars = [(datetime.fromisoformat(x["day"]).timestamp(), x["irr_kwh"])
                for x in (forecast.get("past") or []) + forecast["days"]]
        bars = [b for b in bars if b[0] >= since - DAY]
        out.append({"title": "Sole al giorno", "unit": "kWh/m²", "zero": True,
                    "series": [{"name": "Irraggiamento", "color": C[3], "points": bars, "kind": "bar", "step": DAY}]})
    if "noise" in panels:
        noise = [(h["ts"], h["noise"]) for h in hist if h.get("noise") is not None]
        rssi = [(h["ts"], h["rssi"]) for h in hist if h.get("rssi") is not None]
        out.append({"title": "Rumore di fondo e RSSI", "unit": "dBm", "dec": 0,
                    "note": f"rumore ora {noise[-1][1]:.0f} dBm" if noise else None,
                    "series": [{"name": "Rumore", "color": C[1], "points": _thin(noise)},
                               {"name": "RSSI ultimo pacchetto", "color": C[0], "points": _thin(rssi)}]})
    if "snr" in panels:
        snr = [(h["ts"], h["snr"]) for h in hist if h.get("snr") is not None]
        series = [{"name": "SNR ultimo pacchetto", "color": C[2], "points": _thin(snr)}]
        out.append({"title": "SNR", "unit": "dB", "series": series})
    if "traffic" in panels:
        rx = rates(hist, "nb_recv")
        tx = rates(hist, "nb_sent")
        dup = _rates_get(hist, _sum_key("flood_dups", "direct_dups"))
        series = [{"name": "Ricevuti", "color": C[0], "points": _thin(rx)},
                  {"name": "Inviati", "color": C[1], "points": _thin(tx)}]
        if dup:
            series.append({"name": "Duplicati", "color": C[4], "points": _thin(dup)})
        out.append({"title": "Traffico", "unit": "pacchetti/h", "zero": True, "int": True, "series": series})
    return out, t1


def _rates_get(hist, get, scale=3600):
    """Velocità di un contatore tra due letture. Dopo un riavvio (contatore o uptime che
    tornano indietro) quel tratto si salta."""
    out = []
    for a, b in zip(hist, hist[1:]):
        va, vb, dt = get(a), get(b), b["ts"] - a["ts"]
        if va is None or vb is None or dt <= 0 or vb < va:
            continue
        if a.get("uptime") is not None and b.get("uptime") is not None and b["uptime"] < a["uptime"]:
            continue
        out.append(((a["ts"] + b["ts"]) / 2, (vb - va) / dt * scale))
    return out


def repeater(core, name, days=1, now=None, contacts=None, panels=None):
    now = int(now or time.time())
    days = max(1, min(int(days), 90))
    forecast = None
    solar = getattr(core, "solar", None)
    if solar:
        try:
            forecast = solar.forecast(name, now, contacts)
        except Exception:
            forecast = None
    if panels is None:
        panels = ("bat", "noise", "snr", "traffic")
        if forecast and not forecast.get("error") and days >= 7:
            panels = ("bat", "sun", "noise", "traffic")
    # la previsione (una settimana) si disegna solo dove non schiaccia il periodo richiesto
    ps, t1 = repeater_panels(core, name, days, now, panels, forecast if 7 <= days <= 30 else None)
    st = core.db._one("SELECT COUNT(*) AS n, SUM(ok) AS ok FROM repeater_status WHERE name=? AND ts >= ?",
                      (name, now - days * DAY)) or {}
    sub = period_text(days)
    if st.get("n"):
        sub += f" · ha risposto a {st['ok'] or 0} richieste su {st['n']} ({(st['ok'] or 0) / st['n'] * 100:.0f}%)"
    title = f"📡 {name}"
    if not any(p["series"] and any(s["points"] for s in p["series"]) for p in ps):
        return title, None
    png = charts.time_chart(f"Ripetitore {name}", ps, now - days * DAY, t1, sub, now=now if t1 > now else None)
    return title, png


# ---------------------------------------------------------------- gateway
def gateway(core, days=1, now=None, name=None):
    now = int(now or time.time())
    days = max(1, min(int(days), 90))
    hist = core.db.gateway_history(now - days * DAY)
    name = name or "Gateway"
    noise = [(h["ts"], h["noise"]) for h in hist if h.get("noise") is not None]
    ps = [{"title": "Rumore di fondo", "unit": "dBm", "dec": 0,
           "note": f"ora {noise[-1][1]:.0f} dBm" if noise else None,
           "series": [{"name": "Rumore", "color": C[1], "points": _thin(noise)}]},
          {"title": "Traffico", "unit": "pacchetti/h", "zero": True, "int": True,
           "series": [{"name": "Ricevuti", "color": C[0], "points": _thin(rates(hist, "nb_recv"))},
                      {"name": "Inviati", "color": C[1], "points": _thin(rates(hist, "nb_sent"))}]},
          {"title": "Tempo in aria", "unit": "%", "zero": True,
           "series": [{"name": "In trasmissione", "color": C[1], "points": _thin(rates(hist, "tx_air", 100))},
                      {"name": "In ricezione", "color": C[0], "points": _thin(rates(hist, "rx_air", 100))}]}]
    title = f"📻 {name}"
    if not hist:
        return title, None
    return title, charts.time_chart(f"Gateway {name}", ps, now - days * DAY, now, period_text(days))


# ---------------------------------------------------------------- dispositivi seguiti
def tracker(core, tid, days=1, now=None):
    now = int(now or time.time())
    days = max(1, min(int(days), 90))
    db = core.db
    t = db.tracker(tid)
    if not t:
        return "?", None
    since = now - days * DAY
    title = f"📍 {t['label']}"
    ps = []
    batt = [(p["ts"], p["batt_v"]) for p in db.positions_since(tid, since) if p.get("batt_v")]
    if not batt:
        batt = [(h["ts"], h["value"]) for h in db.sensor_history(tid, since) if h["type"] == "voltage" and h["channel"] == 1]
    lim = t.get("low_battery_v")
    if batt:
        ps.append({"title": "Batteria", "unit": "V", "note": f"ora {_v(batt[-1][1])} V",
                   "threshold": (lim, f"soglia {_v(lim)} V") if lim else None,
                   "series": [{"name": "Batteria", "color": C[0], "points": _thin(batt), "mark_last": True}]})
    polls = db._all("SELECT ts, ok FROM tracker_polls WHERE tracker_id=? AND ts >= ? ORDER BY ts", (tid, since))
    if polls:
        size = 3600 if days <= 2 else 6 * 3600 if days <= 7 else DAY
        ok = _bucket([(p["ts"], 1 if p["ok"] else 0) for p in polls], size)
        ko = _bucket([(p["ts"], 0 if p["ok"] else 1) for p in polls], size)
        n_ok = sum(1 for p in polls if p["ok"])
        ps.append({"title": "Richieste di posizione", "zero": True, "int": True,
                   "note": f"risposte {n_ok} su {len(polls)} ({n_ok / len(polls) * 100:.0f}%)",
                   "series": [{"name": "Con risposta", "color": C[0], "points": [x for x in ok if x[1]], "kind": "bar",
                               "step": size, "frac": 0.5},
                              {"name": "Senza risposta", "color": C[1], "points": [x for x in ko if x[1]], "kind": "bar",
                               "step": size, "frac": 0.5, "offset": 0.5}]})
    sens = {}
    for h in db.sensor_history(tid, since):
        if isinstance(h["value"], (int, float)) and not (h["type"] == "voltage" and h["channel"] == 1):
            sens.setdefault((h["type"], h["channel"]), []).append((h["ts"], h["value"]))
    for (typ, ch), pts in list(sens.items())[:3]:
        info = sensor_info(typ, ch)
        ps.append(_sensor_panel(info, pts, db.sensor_rules(tid), typ, ch))
    if not ps:
        return title, None
    return title, charts.time_chart(f"{t['label']}", ps, since, now, period_text(days))


def _sensor_panel(info, pts, rules=(), typ=None, ch=None, threshold=None):
    rule = next((r for r in rules if r["type"] == typ and r["channel"] == ch), None)
    thr = threshold if threshold is not None else (rule["value"] if rule else None)
    unit = info.get("unit") or ""
    return {"title": info["label"], "unit": unit, "note": f"ora {_v(pts[-1][1], 1)} {unit}".strip() if pts else None,
            "threshold": (thr, f"soglia {_v(thr, 1)} {unit}".strip()) if thr is not None else None,
            "series": [{"name": info["label"], "color": C[2], "points": _thin(pts), "mark_last": True}]}


# ---------------------------------------------------------------- rete
def network(core, days=7, now=None):
    now = int(now or time.time())
    days = max(1, min(int(days), 90))
    db = core.db
    since = now - days * DAY
    size = 3600 if days <= 2 else DAY
    rx = [(r["hour"], r["n"]) for r in db._all("SELECT hour, SUM(n) AS n FROM rx_hourly WHERE hour >= ? GROUP BY hour",
                                               (since - since % 3600,))]
    try:
        with core.netstats.lock:
            pending = dict(core.netstats.counts)
        for (h, _t), n in pending.items():
            if h >= since - since % 3600:
                rx.append((h, n))
    except AttributeError:
        pass
    adv = [(r["ts"], 1) for r in db._all("SELECT ts FROM node_adverts WHERE ts >= ?", (since,))]
    ps = []
    if size == DAY:
        nodes = db._all("SELECT date(ts, 'unixepoch', 'localtime') AS d, COUNT(DISTINCT key) AS n FROM node_adverts "
                        "WHERE ts >= ? GROUP BY d", (since,))
        pts = [(datetime.fromisoformat(r["d"]).timestamp(), r["n"]) for r in nodes]
        ps.append({"title": "Nodi attivi al giorno", "unit": "nodi", "zero": True, "int": True,
                   "series": [{"name": "Nodi", "color": C[0], "points": pts, "kind": "bar", "step": DAY}]})
    else:
        nodes = db._all("SELECT ts - ts % 3600 AS h, COUNT(DISTINCT key) AS n FROM node_adverts WHERE ts >= ? GROUP BY h",
                        (since,))
        ps.append({"title": "Nodi sentiti all'ora", "unit": "nodi", "zero": True, "int": True,
                   "series": [{"name": "Nodi", "color": C[0], "points": [(r["h"], r["n"]) for r in nodes],
                               "kind": "bar", "step": 3600}]})
    if rx:
        ps.append({"title": "Pacchetti sentiti dal gateway", "unit": "al giorno" if size == DAY else "all'ora",
                   "zero": True, "int": True,
                   "series": [{"name": "Pacchetti", "color": C[2], "points": _bucket(rx, size), "kind": "bar", "step": size}]})
    ps.append({"title": "Advert ricevuti", "unit": "al giorno" if size == DAY else "all'ora", "zero": True, "int": True,
               "series": [{"name": "Advert", "color": C[4], "points": _bucket(adv, size), "kind": "bar", "step": size}]})
    if not any(s["points"] for p in ps for s in p["series"]):
        return "📶 Rete", None
    start = since if size < DAY else datetime.fromtimestamp(since).replace(hour=0, minute=0, second=0).timestamp() + DAY
    return "📶 Rete", charts.time_chart("Rete MeshCore", ps, start, now, period_text(days))


# ---------------------------------------------------------------- grafici sotto gli avvisi
def alert_chart(core, spec, now=None, contacts=None):
    """spec: ("rep", nome[, "solar"]) · ("trk", id) batteria del dispositivo ·
    ("sens", id, tipo, canale, soglia). Ultime 48 ore, un'immagine piccola."""
    now = int(now or time.time())
    kind = spec[0]
    if kind == "rep":
        name = spec[1]
        if len(spec) > 2 and spec[2] == "solar":
            _t, png = repeater(core, name, 7, now, contacts, panels=("bat", "sun"))
            return png
        return repeater(core, name, 2, now, contacts, panels=("bat", "noise"))[1]
    if kind == "trk":
        t = core.db.tracker(int(spec[1]))
        if not t:
            return None
        since = now - 2 * DAY
        batt = [(p["ts"], p["batt_v"]) for p in core.db.positions_since(t["id"], since) if p.get("batt_v")]
        if len(batt) < 2:
            return None
        lim = t.get("low_battery_v")
        ps = [{"title": "Batteria", "unit": "V", "note": f"ora {_v(batt[-1][1])} V",
               "threshold": (lim, f"soglia {_v(lim)} V") if lim else None,
               "series": [{"name": "Batteria", "color": C[0], "points": _thin(batt), "mark_last": True}]}]
        return charts.time_chart(t["label"], ps, since, now, period_text(2))
    if kind == "sens":
        t = core.db.tracker(int(spec[1]))
        if not t:
            return None
        typ, ch = spec[2], int(spec[3])
        thr = spec[4] if len(spec) > 4 else None
        since = now - 2 * DAY
        pts = [(h["ts"], h["value"]) for h in core.db.sensor_history(t["id"], since)
               if h["type"] == typ and h["channel"] == ch and isinstance(h["value"], (int, float))]
        if len(pts) < 2:
            return None
        return charts.time_chart(t["label"], [_sensor_panel(sensor_info(typ, ch), pts, threshold=thr)],
                                 since, now, period_text(2))
    return None


def targets(core):
    """Cosa si può disegnare con /grafico: [(tipo, id, etichetta)]."""
    out = [("r", r["name"], f"📡 {r['name']}") for r in core.db.repeaters()]
    if core.db._one("SELECT 1 AS n FROM gateway_stats LIMIT 1"):
        out.append(("g", "gw", "📻 Gateway"))
    out += [("t", str(t["id"]), f"📍 {t['label']}") for t in core.db.trackers()]
    out.append(("n", "rete", "📶 Rete"))
    return out


def find(core, text):
    """Nome scritto dopo /grafico → (tipo, id) o None."""
    q = (text or "").strip().lower()
    if not q:
        return None
    if q in ("rete", "mesh", "network"):
        return ("n", "rete")
    if q in ("gateway", "gw", "radio"):
        return ("g", "gw")
    reps = [r["name"] for r in core.db.repeaters()]
    hit = next((n for n in reps if n.lower() == q), None) or next((n for n in reps if n.lower().startswith(q)), None) \
        or next((n for n in reps if q in n.lower()), None)
    if hit:
        return ("r", hit)
    ts = core.find_trackers(text)
    if len(ts) == 1:
        return ("t", str(ts[0]["id"]))
    return None


def render(core, kind, ident, days, now=None, contacts=None):
    """(titolo, png) per /grafico."""
    if kind == "r":
        return repeater(core, ident, days, now, contacts)
    if kind == "g":
        si = core.mesh.self_info() if hasattr(core.mesh, "self_info") else {}
        return gateway(core, days, now, si.get("name"))
    if kind == "t":
        return tracker(core, int(ident), days, now)
    if kind == "n":
        return network(core, days, now)
    return "?", None

