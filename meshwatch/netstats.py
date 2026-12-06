"""Statistiche della rete MeshCore.

Raccoglie:
- ogni nodo sentito dal gateway (advert ricevuti: prima e ultima volta, salti, SNR, RSSI);
- i pacchetti sentiti dalla radio, contati per ora e per tipo (tenuti in memoria e scritti
  ogni pochi minuti, per non consumare la SD con una scrittura a ogni pacchetto);
- i tratti radio letti nel percorso dei pacchetti in flood (chi ha sentito chi), per la mappa
  della rete e i punti critici;
- avvisi su Telegram per i nodi nuovi e per quelli che non si sentono più.

Calcola per la pagina Statistiche: andamento della rete, disponibilità dei ripetitori,
previsione della batteria, confronto tra ripetitori e qualità dei collegamenti nel tempo.
"""
import asyncio
import logging
import math
import threading
import time
from datetime import date, datetime, timedelta

log = logging.getLogger("meshwatch.netstats")

# tipi di pacchetto MeshCore (header del pacchetto, bit 2-5)
PTYPES = {0: "Richieste", 1: "Risposte", 2: "Messaggi privati", 3: "Conferme (ACK)", 4: "Advert",
          5: "Messaggi nei canali", 6: "Dati nei canali", 7: "Login", 8: "Percorsi", 9: "Trace",
          10: "Multiparte", 11: "Controllo", 15: "Personalizzati"}
ADVERT = 4
TRACE = 9            # nel percorso di un trace ci sono gli SNR, non i prefissi dei ripetitori
FLOOD_ROUTES = (0, 1)   # flood con e senza codice di trasporto: ogni ripetitore aggiunge il suo prefisso
GONE_MODES = ("off", "repeaters", "all")
WEEKDAYS_IT = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
DAY = 86400


def _day(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _last_days(n):
    today = date.today()
    return [(today - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def _avg(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def _thin(pts, n=240):
    """Al massimo n punti per i grafici (il Raspberry manda meno dati al telefono)."""
    if len(pts) <= n:
        return pts
    step = len(pts) / n
    return [pts[int(i * step)] for i in range(n - 1)] + [pts[-1]]


def counter_rates(history, get, uptime="uptime"):
    """Velocità media di un contatore che cresce di continuo: (somma degli incrementi, secondi).
    Dopo un riavvio del nodo il contatore riparte da zero: quel tratto si salta."""
    inc = secs = 0
    for a, b in zip(history, history[1:]):
        va, vb, dt = get(a), get(b), b["ts"] - a["ts"]
        if va is None or vb is None or dt <= 0 or vb < va:
            continue
        if a.get(uptime) is not None and b.get(uptime) is not None and b[uptime] < a[uptime]:
            continue
        inc += vb - va
        secs += dt
    return (inc, secs) if secs else (None, None)


def km(lat1, lon1, lat2, lon2):
    """Distanza in linea d'aria in km (formula dell'emisenoverso)."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))


def _pos(lat, lon):
    """Posizione valida o None (0,0 = nessuna posizione)."""
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    return (lat, lon)


# limiti di trasmissione (duty cycle) delle bande libere europee, ETSI EN 300 220:
# (da MHz, a MHz, % del tempo, nome della banda). Fuori da queste bande non c'è un limite.
DUTY_BANDS = [
    (869.4, 869.65, 10.0, "869,4–869,65 MHz (10%)"),
    (868.7, 869.2, 0.1, "868,7–869,2 MHz (0,1%)"),
    (863.0, 870.0, 1.0, "863–870 MHz (1%)"),
    (433.05, 434.79, 10.0, "433 MHz (10%)"),
]


def duty_limit(freq_mhz, override=None):
    """(limite in % del tempo, descrizione) per la frequenza della radio. override dal config
    (duty_cycle_pct): 0 = nessun limite."""
    if override is not None:
        try:
            v = float(override)
            return (v, f"impostato nel config ({v:g}%)") if v > 0 else (None, "nessun limite (config)")
        except (TypeError, ValueError):
            pass
    try:
        f = float(freq_mhz)
    except (TypeError, ValueError):
        return None, None
    for lo, hi, pct, name in DUTY_BANDS:
        if lo <= f <= hi:
            return pct, name
    return None, "nessun limite di tempo per questa frequenza"


def air_buckets(hist, tx_get, rx_get, bucket=3600, uptime="uptime"):
    """Airtime (tx e rx) per intervallo di tempo, in % del tempo: {inizio: [tx_s, rx_s, secondi]}.
    I contatori crescono di continuo; dopo un riavvio ripartono e quel tratto si salta."""
    out = {}
    for a, b in zip(hist, hist[1:]):
        dt = b["ts"] - a["ts"]
        ta, tb, ra, rb = tx_get(a), tx_get(b), rx_get(a), rx_get(b)
        if dt <= 0 or dt > 6 * 3600 or ta is None or tb is None or tb < ta:
            continue
        if a.get(uptime) is not None and b.get(uptime) is not None and b[uptime] < a[uptime]:
            continue
        rx = rb - ra if ra is not None and rb is not None and rb >= ra else 0
        k = b["ts"] - b["ts"] % bucket
        cur = out.setdefault(k, [0, 0, 0])
        cur[0] += tb - ta
        cur[1] += rx
        cur[2] += dt
    return out


def linear_slope(pts):
    """Pendenza (valore al giorno) della retta che passa meglio tra i punti [(ts, valore)]."""
    n = len(pts)
    if n < 2:
        return None
    xs = [p[0] / DAY for p in pts]
    ys = [p[1] for p in pts]
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if not den:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


class NetStats:
    FLUSH_S = 120          # ogni quanto si scrivono i contatori dei pacchetti e si legge la rubrica
    DUP_S = 600            # lo stesso advert ripetuto da più ripetitori arriva più volte

    def __init__(self, core):
        self.core = core
        self.db = core.db
        self.lock = threading.Lock()     # i contatori si leggono anche dal thread delle statistiche
        self.counts = {}                 # (ora, tipo) -> pacchetti non ancora scritti
        self.heard = {}                  # (a, b) -> [volte, ultima volta] non ancora scritti
        self.outbox = []                 # avvisi senza un ciclo asyncio (solo nei test)

    # ---------- impostazioni degli avvisi
    def alert_settings(self):
        mode = self.db.get("node_alert_gone", "off")
        try:
            hours = max(1, int(self.db.get("node_gone_h", 72) or 72))
        except ValueError:
            hours = 72
        return {"new": self.db.get("node_alert_new", "0") == "1",
                "gone": mode if mode in GONE_MODES else "off", "gone_h": hours}

    def set_alert_settings(self, new=None, gone=None, gone_h=None):
        if new is not None:
            self.db.set("node_alert_new", "1" if new else "0")
        if gone_h is not None:
            self.db.set("node_gone_h", int(gone_h))
        if gone is not None:
            self.db.set("node_alert_gone", gone)
        if gone is not None or gone_h is not None:
            # i nodi già spariti adesso non mandano una raffica di avvisi: vale da qui in poi
            st = self.alert_settings()
            self.db._exec("UPDATE nodes SET gone_notified=1 WHERE last_seen < ?",
                          (int(time.time()) - st["gone_h"] * 3600,))
        return self.alert_settings()

    def _notify(self, text):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self.outbox.append(text)
            return
        task = loop.create_task(self.core.notify(text))
        self.core.tasks.add(task)
        task.add_done_callback(self.core.tasks.discard)

    def _gateway_key(self):
        si = self.core.mesh.self_info() if hasattr(self.core.mesh, "self_info") else {}
        return (si.get("public_key") or "").lower()

    # ---------- raccolta
    def record_rx(self, d, now=None):
        """Un pacchetto sentito dalla radio (vedi Mesh._on_rx_log)."""
        ptype = d.get("payload_type")
        if ptype is None or ptype < 0:
            return
        now = int(now or time.time())
        hour = now - now % 3600
        with self.lock:
            self.counts[(hour, ptype)] = self.counts.get((hour, ptype), 0) + 1
        self.record_path(d, now)
        if ptype == ADVERT and d.get("adv_key"):
            self.record_advert(d["adv_key"], name=d.get("adv_name"), type=d.get("adv_type"),
                               lat=d.get("adv_lat"), lon=d.get("adv_lon"), adv_ts=d.get("adv_timestamp"),
                               hops=d.get("path_len"), snr=d.get("snr"), rssi=d.get("rssi"), now=now)

    def record_path(self, d, now):
        """Tratti radio di un pacchetto in flood. Il percorso elenca, in ordine, i ripetitori che
        l'hanno ritrasmesso: due prefissi consecutivi si sentono tra loro, l'ultimo è stato sentito
        dal gateway e, per un advert, il primo ha sentito chi l'ha mandato."""
        if d.get("route_type") not in FLOOD_ROUTES or d.get("payload_type") == TRACE:
            return
        size = 2 * (d.get("path_hash_size") or 1)
        raw = (d.get("path") or "").lower()
        hops = [raw[i:i + size] for i in range(0, len(raw) - size + 1, size)]
        if not hops:
            return
        chain = list(hops) + ["gw"]
        origin = (d.get("adv_key") or "").lower() if d.get("payload_type") == ADVERT else ""
        if len(origin) >= 12:
            chain.insert(0, "gw" if origin == self._gateway_key() else origin)
        with self.lock:
            for a, b in zip(chain, chain[1:]):
                if a == b:
                    continue
                key = (a, b) if a < b else (b, a)
                cur = self.heard.setdefault(key, [0, now])
                cur[0] += 1
                cur[1] = max(cur[1], now)

    def record_advert(self, key, name=None, type=None, lat=None, lon=None, adv_ts=None,
                      hops=None, snr=None, rssi=None, now=None, seeded=False):
        key = (key or "").lower()
        if len(key) < 12 or key == self._gateway_key():   # il nostro advert ripetuto dai ripetitori
            return
        now = int(now or time.time())
        if lat is not None and lon is not None and lat == 0 and lon == 0:
            lat = lon = None
        if hops is not None and hops < 0:
            hops = None
        db = self.db
        row = db._one("SELECT * FROM nodes WHERE key=?", (key,))
        if row and adv_ts and row["last_adv_ts"] == adv_ts:
            # stesso advert arrivato per un'altra strada: tieni il percorso più corto e il segnale
            if now - (row["last_seen"] or 0) <= self.DUP_S:
                upd = {}
                if hops is not None and (row["hops"] is None or hops < row["hops"]):
                    upd["hops"] = hops
                if snr is not None and row["snr"] is None:
                    upd["snr"], upd["rssi"] = snr, rssi
                if upd:
                    db._exec(f"UPDATE nodes SET {','.join(k + '=?' for k in upd)} WHERE key=?", (*upd.values(), key))
                    db._exec(f"UPDATE node_adverts SET {','.join(k + '=?' for k in upd)} WHERE key=? AND ts=?",
                             (*upd.values(), key, row["last_seen"]))
            return
        first_run = db.get("nodes_since") is None
        if first_run:
            db.set("nodes_since", now)
        if not row:
            seeded = seeded or first_run
            db._exec("INSERT INTO nodes (key, name, type, first_seen, last_seen, adverts, last_adv_ts, lat, lon, "
                     "hops, snr, rssi, seeded) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (key, name, type, now, now, 1, adv_ts, lat, lon, hops, snr, rssi, 1 if seeded else 0))
            db._exec("INSERT INTO node_adverts VALUES (?,?,?,?,?)", (now, key, hops, snr, rssi))
            if not seeded and self.alert_settings()["new"]:
                self._notify(self._new_text(name or key[:8], type, hops, snr))
            return
        db._exec("UPDATE nodes SET name=COALESCE(?, name), type=COALESCE(?, type), last_seen=?, adverts=adverts+1, "
                 "last_adv_ts=?, lat=COALESCE(?, lat), lon=COALESCE(?, lon), hops=?, snr=?, rssi=?, gone_notified=0 "
                 "WHERE key=?", (name or None, type, now, adv_ts, lat, lon, hops, snr, rssi, key))
        db._exec("INSERT INTO node_adverts VALUES (?,?,?,?,?)", (now, key, hops, snr, rssi))
        if row["gone_notified"] and self._gone_applies(type or row["type"]):
            away = (now - (row["last_seen"] or now)) / 3600
            self._notify(f"📶 {name or row['name'] or key[:8]} di nuovo sentito dopo "
                         + (f"{away / 24:.0f} giorni." if away >= 48 else f"{away:.0f} ore."))

    @staticmethod
    def _new_text(name, type, hops, snr):
        bits = [type] if type else []
        if hops is not None:
            bits.append("diretto" if hops == 0 else f"{hops} salti")
        if snr is not None:
            bits.append(f"SNR {snr:.1f} dB")
        return f"🆕 Nuovo nodo sentito: {name}" + (f" ({', '.join(bits)})" if bits else "")

    def _gone_applies(self, type):
        mode = self.alert_settings()["gone"]
        return mode == "all" or (mode == "repeaters" and type == "ripetitore")

    def sync_contacts(self, contacts, now=None):
        """Rubrica della radio: un advert ricevuto quando il firmware non manda i pacchetti
        grezzi (o mentre il programma era fermo) cambia l'orario dell'ultimo advert del contatto.
        Al primo avvio i contatti già in rubrica entrano nello storico senza contare come nuovi."""
        now = int(now or time.time())
        first_run = self.db.get("nodes_since") is None
        known = {r["key"]: r for r in self.db._all("SELECT key, last_adv_ts FROM nodes")}
        for c in contacts:
            key = (c.get("public_key") or "").lower()
            adv = c.get("last_advert")
            if not key or not adv:
                continue
            r = known.get(key)
            if r and r["last_adv_ts"] == adv:
                continue
            if first_run or not r and adv < now - 7 * DAY:
                # già in rubrica (o sentito tanto tempo fa): entra nello storico senza contare un advert
                seen = adv if now - 365 * DAY < adv <= now else now
                self.db._exec("INSERT OR IGNORE INTO nodes (key, name, type, first_seen, last_seen, adverts, "
                              "last_adv_ts, lat, lon, hops, seeded) VALUES (?,?,?,?,?,0,?,?,?,?,1)",
                              (key, c.get("name"), c.get("type"), now, seen, adv, c.get("lat"), c.get("lon"),
                               c["hops"] if c.get("hops") is not None and c["hops"] >= 0 else None))
                continue
            self.record_advert(key, name=c.get("name"), type=c.get("type"), lat=c.get("lat"), lon=c.get("lon"),
                               adv_ts=adv, hops=c.get("hops"), now=now)
        if first_run:
            self.db.set("nodes_since", now)

    def check_gone(self, now=None):
        st = self.alert_settings()
        if st["gone"] == "off":
            return []
        now = int(now or time.time())
        sql = "SELECT * FROM nodes WHERE gone_notified=0 AND last_seen < ? AND last_seen >= ?"
        if st["gone"] == "repeaters":
            sql += " AND type='ripetitore'"
        rows = self.db._all(sql, (now - st["gone_h"] * 3600, now - 30 * DAY))
        for r in rows:
            self.db._exec("UPDATE nodes SET gone_notified=1 WHERE key=?", (r["key"],))
            self._notify(f"🔕 {r['name'] or r['key'][:8]}"
                         + (f" ({r['type']})" if r["type"] else "")
                         + f" non si sente da più di {st['gone_h']} ore.")
        return rows

    def flush(self):
        with self.lock:
            items, self.counts = self.counts, {}
            heard, self.heard = self.heard, {}
        if not items and not heard:
            return 0
        with self.db.lock:
            self.db.conn.executemany(
                "INSERT INTO rx_hourly VALUES (?,?,?) ON CONFLICT(hour, ptype) DO UPDATE SET n=n+excluded.n",
                [(h, t, n) for (h, t), n in items.items()])
            self.db.conn.executemany(
                "INSERT INTO heard_links VALUES (?,?,?,?) ON CONFLICT(a, b) DO UPDATE SET n=n+excluded.n, "
                "last_ts=MAX(last_ts, excluded.last_ts)", [(a, b, n, ts) for (a, b), (n, ts) in heard.items()])
            self.db.conn.commit()
        return sum(items.values())

    async def loop(self):
        await asyncio.sleep(20)   # la radio nel frattempo si collega
        while True:
            try:
                if self.core.mesh.connected:
                    self.sync_contacts(self.core.mesh.contacts())
                self.check_gone()
                await asyncio.to_thread(self.flush)
            except Exception as e:
                log.exception("Statistiche della rete: %s", e)
            await asyncio.sleep(self.FLUSH_S)

    # ---------- calcoli per la pagina
    def _rx_rows(self, since):
        rows = self.db._all("SELECT hour, ptype, n FROM rx_hourly WHERE hour >= ?", (since - since % 3600,))
        with self.lock:
            pending = dict(self.counts)
        merged = {}
        for r in rows:
            merged[(r["hour"], r["ptype"])] = r["n"]
        for k, n in pending.items():
            if k[0] >= since - since % 3600:
                merged[k] = merged.get(k, 0) + n
        return merged

    def summary(self, now):
        st = self.alert_settings()
        one = lambda sql, *a: (self.db._one(sql, a) or {}).get("n") or 0   # noqa: E731
        rx = self._rx_rows(now - DAY)
        any_rx = bool(rx) or bool(self.db._one("SELECT 1 AS n FROM rx_hourly LIMIT 1"))
        return {
            "nodes": one("SELECT COUNT(*) AS n FROM nodes"),
            "active_24h": one("SELECT COUNT(*) AS n FROM nodes WHERE last_seen >= ?", now - DAY),
            "active_7d": one("SELECT COUNT(*) AS n FROM nodes WHERE last_seen >= ?", now - 7 * DAY),
            "new_7d": one("SELECT COUNT(*) AS n FROM nodes WHERE first_seen >= ? AND seeded=0", now - 7 * DAY),
            "gone": one("SELECT COUNT(*) AS n FROM nodes WHERE last_seen < ? AND last_seen >= ?",
                        now - st["gone_h"] * 3600, now - 30 * DAY),
            "adverts_24h": one("SELECT COUNT(*) AS n FROM node_adverts WHERE ts >= ?", now - DAY),
            "packets_24h": sum(rx.values()) if any_rx else None,
            "since": int(self.db.get("nodes_since") or 0) or None,
            "gone_h": st["gone_h"],
            # stessi valori nel periodo precedente (24-48 ore fa, 7-14 giorni fa): per le tendenze
            "prev": {
                "active_24h": one("SELECT COUNT(DISTINCT key) AS n FROM node_adverts WHERE ts >= ? AND ts < ?",
                                  now - 2 * DAY, now - DAY),
                "nodes": one("SELECT COUNT(*) AS n FROM nodes WHERE first_seen < ?", now - 7 * DAY),
                "new_7d": one("SELECT COUNT(*) AS n FROM nodes WHERE first_seen >= ? AND first_seen < ? AND seeded=0",
                              now - 14 * DAY, now - 7 * DAY),
                "adverts_24h": one("SELECT COUNT(*) AS n FROM node_adverts WHERE ts >= ? AND ts < ?",
                                   now - 2 * DAY, now - DAY),
                "packets_24h": (sum(n for (h, _), n in self._rx_rows(now - 2 * DAY).items() if h < now - DAY)
                                if any_rx else None),
            },
        }

    def nodes(self, now, days=7):
        """Storico dei nodi. adverts_7d sono sempre gli advert in 7 giorni (riepiloghi, dashboard
        pubblica); adverts_p quelli nel periodo scelto sulla pagina. dist_km: distanza dal gateway."""
        rows = self.db._all("SELECT key, name, type, first_seen, last_seen, adverts, lat, lon, hops, snr, rssi, seeded "
                            "FROM nodes ORDER BY last_seen DESC LIMIT 1000")
        q = "SELECT key, COUNT(*) AS n, AVG(snr) AS snr, MIN(hops) AS hops FROM node_adverts WHERE ts >= ? GROUP BY key"
        week = {r["key"]: r for r in self.db._all(q, (now - 7 * DAY,))}
        period = week if days == 7 else {r["key"]: r for r in self.db._all(q, (now - days * DAY,))}
        gw = self._gateway_pos()
        for r in rows:
            w = week.get(r["key"]) or {}
            r["adverts_7d"] = w.get("n", 0)
            r["adverts_p"] = (period.get(r["key"]) or {}).get("n", 0)
            r["snr_7d"] = round(w["snr"], 1) if w.get("snr") is not None else None
            r["hops_min_7d"] = w.get("hops")
            r["new"] = not r.pop("seeded") and r["first_seen"] >= now - 7 * DAY
            p = _pos(r["lat"], r["lon"])
            d = km(*gw, *p) if gw and p else None
            r["dist_km"] = round(d, 2) if d is not None else None
        return rows

    def _gateway_pos(self):
        si = self.core.mesh.self_info() if hasattr(self.core.mesh, "self_info") else {}
        si = si or {}
        return _pos(si.get("adv_lat", si.get("lat")), si.get("adv_lon", si.get("lon")))

    def trend(self, now, days):
        since = now - days * DAY
        per_day = {d: {"day": d, "nodes": 0, "adverts": 0, "new": 0, "reps": 0, "others": 0} for d in _last_days(days)}
        # nodi attivi del giorno divisi in: nuovi (comparsi quel giorno), ripetitori, altri nodi già noti
        for r in self.db._all(
                "SELECT d, COUNT(*) AS nodes, SUM(adv) AS adverts, SUM(isnew) AS new, "
                "SUM(CASE WHEN isnew=0 AND type='ripetitore' THEN 1 ELSE 0 END) AS reps FROM ("
                " SELECT date(a.ts, 'unixepoch', 'localtime') AS d, a.key, COUNT(*) AS adv, n.type AS type,"
                " CASE WHEN n.seeded=0 AND date(n.first_seen, 'unixepoch', 'localtime') = "
                "  date(a.ts, 'unixepoch', 'localtime') THEN 1 ELSE 0 END AS isnew"
                " FROM node_adverts a LEFT JOIN nodes n ON n.key = a.key WHERE a.ts >= ? GROUP BY d, a.key"
                ") GROUP BY d", (since,)):
            if r["d"] in per_day:
                per_day[r["d"]].update(nodes=r["nodes"], adverts=r["adverts"], reps=r["reps"] or 0)
        for r in self.db._all("SELECT date(first_seen, 'unixepoch', 'localtime') AS d, COUNT(*) AS n FROM nodes "
                              "WHERE first_seen >= ? AND seeded=0 GROUP BY d", (since,)):
            if r["d"] in per_day:
                per_day[r["d"]]["new"] = r["n"]
        for v in per_day.values():
            v["others"] = max(0, v["nodes"] - v["reps"] - v["new"])
        # ultime 48 ore, ora per ora: pacchetti sentiti e advert
        start = now - now % 3600 - 47 * 3600
        hours = {start + i * 3600: {"hour": start + i * 3600, "packets": 0, "adverts": 0} for i in range(48)}
        rx = self._rx_rows(start)
        for (h, _t), n in rx.items():
            if h in hours:
                hours[h]["packets"] += n
        for r in self.db._all("SELECT ts - ts % 3600 AS h, COUNT(*) AS n FROM node_adverts WHERE ts >= ? GROUP BY h", (start,)):
            if r["h"] in hours:
                hours[r["h"]]["adverts"] = r["n"]
        # mappa di calore giorno della settimana × ora: pacchetti medi all'ora
        heat_rx = self._rx_rows(since)
        source = "packets"
        if heat_rx:
            per_hour = {}
            for (h, _t), n in heat_rx.items():
                per_hour[h] = per_hour.get(h, 0) + n
        else:
            source = "adverts"
            per_hour = {r["h"]: r["n"] for r in self.db._all(
                "SELECT ts - ts % 3600 AS h, COUNT(*) AS n FROM node_adverts WHERE ts >= ? GROUP BY h", (since,))}
        tot = [[0] * 24 for _ in range(7)]
        cnt = [[0] * 24 for _ in range(7)]
        for h, n in per_hour.items():
            lt = time.localtime(h)
            tot[lt.tm_wday][lt.tm_hour] += n
            cnt[lt.tm_wday][lt.tm_hour] += 1
        heat = [[round(tot[d][h] / cnt[d][h], 1) if cnt[d][h] else None for h in range(24)] for d in range(7)]
        types = {}
        for (h, t), n in self._rx_rows(now - DAY).items():
            types[t] = types.get(t, 0) + n
        return {"days": list(per_day.values()), "hours": list(hours.values()),
                "heat": heat, "heat_source": source,
                "types": sorted(({"type": t, "label": PTYPES.get(t, f"Tipo {t}"), "n": n} for t, n in types.items()),
                                key=lambda x: -x["n"])}

    def availability(self, now):
        out = []
        today = _last_days(30)
        start48 = now - now % 3600 - 47 * 3600
        for rep in self.db.repeaters():
            rows = self.db._all("SELECT ts, ok FROM repeater_status WHERE name=? AND ts >= ? ORDER BY ts",
                                (rep["name"], now - 30 * DAY))

            def pct(since):
                sel = [r["ok"] for r in rows if r["ts"] >= since]
                return round(sum(sel) / len(sel) * 100, 1) if sel else None

            def pct_between(a, b):
                sel = [r["ok"] for r in rows if a <= r["ts"] < b]
                return round(sum(sel) / len(sel) * 100, 1) if sel else None
            days = {d: [0, 0] for d in today}
            hours = {start48 + i * 3600: [0, 0] for i in range(48)}
            for r in rows:
                d = _day(r["ts"])
                if d in days:
                    days[d][0] += r["ok"]
                    days[d][1] += 1
                h = r["ts"] - r["ts"] % 3600
                if h in hours:
                    hours[h][0] += r["ok"]
                    hours[h][1] += 1
            last_ok = next((r["ts"] for r in reversed(rows) if r["ok"]), None)
            offline_since = None
            if rows and not rows[-1]["ok"]:
                fails = [r["ts"] for r in rows if not r["ok"] and (last_ok is None or r["ts"] > last_ok)]
                offline_since = fails[0] if fails else None
            out.append({"name": rep["name"], "pct_24h": pct(now - DAY), "pct_7d": pct(now - 7 * DAY),
                        "pct_prev_7d": pct_between(now - 14 * DAY, now - 7 * DAY),
                        "pct_30d": pct(now - 30 * DAY), "polls_30d": len(rows), "last_ok": last_ok,
                        "online": bool(rows and rows[-1]["ok"]), "offline_since": offline_since,
                        "days": [{"day": d, "ok": v[0], "total": v[1]} for d, v in days.items()],
                        "hours": [{"hour": h, "ok": v[0], "total": v[1]} for h, v in hours.items()]})
        return out

    def battery(self, now):
        thr = self.core.cfg.get("repeater_low_battery_v") or 3.4
        out = []
        for rep in self.db.repeaters():
            rows = self.db._all("SELECT ts, bat_mv FROM repeater_status WHERE name=? AND ok=1 AND bat_mv > 0 "
                                "AND ts >= ? ORDER BY ts", (rep["name"], now - 7 * DAY))
            pts = [(r["ts"], r["bat_mv"]) for r in rows]
            item = {"name": rep["name"], "threshold_v": thr, "points": _thin(pts),
                    "volts": pts[-1][1] / 1000 if pts else None, "slope_mv_day": None, "days_left": None,
                    "trend": None, "swing_mv": None, "solar": False, "daily": []}
            daily = {}
            for ts, mv in pts:
                d = daily.setdefault(_day(ts), [mv, mv])
                d[0], d[1] = min(d[0], mv), max(d[1], mv)
            item["daily"] = [{"day": d, "min": v[0], "max": v[1]} for d, v in daily.items()]
            span = pts[-1][0] - pts[0][0] if pts else 0
            if len(pts) >= 4 and span >= 12 * 3600:
                slope = linear_slope(pts)
                item["slope_mv_day"] = round(slope, 1) if slope is not None else None
                full = [v[1] - v[0] for d, v in daily.items() if d not in (_day(pts[0][0]), _day(now))]
                item["swing_mv"] = round(_avg(full)) if full else None
                item["solar"] = bool(item["swing_mv"] and item["swing_mv"] >= 100)
                if slope is not None:
                    item["trend"] = "giù" if slope < -3 else "su" if slope > 3 else "stabile"
                    cur = pts[-1][1]
                    if cur <= thr * 1000:
                        item["days_left"] = 0
                    elif slope < -3:
                        item["days_left"] = round((cur - thr * 1000) / -slope, 1)
            out.append(item)
        return out

    def compare(self, now, days=1):
        since = now - days * DAY
        rows = []

        def rate(hist, get, pct=False, uptime="uptime"):
            inc, secs = counter_rates(hist, get, uptime)
            if inc is None:
                return None
            return round(inc / secs * (100 if pct else 3600), 2 if pct else 1)

        def add(name, kind, hist, polls, ok, g):
            dups = rate(hist, lambda h: None if h.get("flood_dups") is None else
                        (h.get("flood_dups") or 0) + (h.get("direct_dups") or 0))
            rx = rate(hist, lambda h: h.get("nb_recv"))
            last = hist[-1] if hist else {}
            rows.append({
                "name": name, "kind": kind,
                "online_pct": round(ok / polls * 100, 1) if polls else None,
                "volts": last["bat_mv"] / 1000 if last.get("bat_mv") else None,
                "noise": _avg([h.get("noise") for h in hist]),
                "snr": _avg([h.get("snr") for h in hist]),
                "rssi": _avg([h.get("rssi") for h in hist]),
                "rx_h": rx, "tx_h": rate(hist, lambda h: h.get("nb_sent")),
                "flood_h": rate(hist, lambda h: h.get("sent_flood")),
                "dups_pct": round(dups / rx * 100, 1) if dups is not None and rx else None,
                "errors_h": rate(hist, lambda h: h.get("recv_errors")),
                "air_tx_pct": rate(hist, g["air_tx"], pct=True), "air_rx_pct": rate(hist, g["air_rx"], pct=True),
                "queue_max": max((h.get(g["queue"]) or 0 for h in hist), default=None) if hist else None,
                "uptime": last.get("uptime"), "samples": len(hist)})

        for rep in self.db.repeaters():
            hist = self.db.repeater_history(rep["name"], since)
            st = self.db._one("SELECT COUNT(*) AS n, SUM(ok) AS ok FROM repeater_status WHERE name=? AND ts >= ?",
                              (rep["name"], since)) or {}
            add(rep["name"], "ripetitore", hist, st.get("n") or 0, st.get("ok") or 0,
                {"air_tx": lambda h: h.get("airtime"), "air_rx": lambda h: h.get("rx_airtime"), "queue": "tx_queue"})
        gw = self.db.gateway_history(since)
        if gw:
            name = (self.core.mesh.self_info() or {}).get("name") if hasattr(self.core.mesh, "self_info") else None
            add(name or "Gateway", "gateway", gw, len(gw), len(gw),
                {"air_tx": lambda h: h.get("tx_air"), "air_rx": lambda h: h.get("rx_air"), "queue": "queue_len"})
        for r in rows:
            for k in ("noise", "snr", "rssi"):
                if r[k] is not None:
                    r[k] = round(r[k], 1)
        return rows

    def links(self, now, contacts=()):
        names = {r["key"]: r["name"] for r in self.db._all("SELECT key, name FROM nodes WHERE name IS NOT NULL")}
        for c in contacts:
            names.setdefault((c.get("public_key") or "").lower(), c.get("name"))

        def resolve(prefix):
            p = (prefix or "").lower()
            if not p:
                return None
            return next((n for k, n in names.items() if k.startswith(p)), None)

        groups = {}
        for r in self.db._all("SELECT ts, repeater, prefix, snr FROM link_history WHERE ts >= ? ORDER BY ts",
                              (now - 30 * DAY,)):
            g = groups.setdefault(("nb", r["repeater"], r["prefix"]), [])
            g.append((r["ts"], r["snr"]))
        gw_name = ((self.core.mesh.self_info() or {}).get("name") if hasattr(self.core.mesh, "self_info") else None) or "Gateway"
        for r in self.db._all("SELECT ts, key, snr FROM node_adverts WHERE hops=0 AND snr IS NOT NULL AND ts >= ? "
                              "ORDER BY ts", (now - 30 * DAY,)):
            groups.setdefault(("gw", gw_name, r["key"]), []).append((r["ts"], r["snr"]))
        out = []
        for (kind, a, b), pts in groups.items():
            recent = [v for t, v in pts if t >= now - 7 * DAY]
            prev = [v for t, v in pts if now - 14 * DAY <= t < now - 7 * DAY]
            avg7, avgp = _avg(recent), _avg(prev)
            out.append({"kind": "neighbour" if kind == "nb" else "gateway", "from": a,
                        "to": resolve(b) or b[:8], "prefix": b[:8], "last": pts[-1][1], "last_ts": pts[-1][0],
                        "avg_7d": round(avg7, 1) if avg7 is not None else None,
                        "avg_prev_7d": round(avgp, 1) if avgp is not None else None,
                        "delta": round(avg7 - avgp, 1) if avg7 is not None and avgp is not None else None,
                        "min": min(v for _, v in pts), "max": max(v for _, v in pts),
                        "samples": len(pts), "points": _thin(pts, 120)})
        out.sort(key=lambda x: (x["delta"] is None, x["delta"] if x["delta"] is not None else 0, -x["last_ts"]))
        return out

    # ---------- occupazione del canale e limite di trasmissione (duty cycle)
    def _gw_name(self):
        si = self.core.mesh.self_info() if hasattr(self.core.mesh, "self_info") else {}
        return (si or {}).get("name") or "Gateway"

    def channel(self, now, days=7):
        """Quanto è occupato il canale radio e quanto trasmette ogni radio rispetto al limite di legge.
        Il gateway ascolta sempre: il suo tempo in ricezione + trasmissione è il canale occupato
        visto da casa. Per ogni radio (gateway e ripetitori configurati) la trasmissione media
        e quella dell'ora peggiore, confrontate col limite della banda (1% o 10% in Europa)."""
        since = now - days * DAY
        si = (self.core.mesh.self_info() or {}) if hasattr(self.core.mesh, "self_info") else {}
        freq = si.get("radio_freq")
        limit, band = duty_limit(freq, self.core.cfg.get("duty_cycle_pct"))
        bucket = 3600 if days <= 7 else 6 * 3600
        out = {"freq": freq, "limit_pct": limit, "band": band, "bucket_s": bucket, "points": [],
               "busy_pct": None, "tx_pct": None, "busy_24h": None, "peak": None, "radios": [], "dups_pct": None}
        pct = lambda a, b: round(a / b * 100, 2) if b else None   # noqa: E731

        def radio(name, kind, hist, tx_get, rx_get):
            hours = air_buckets(hist, tx_get, rx_get, 3600)
            if not hours:
                return None
            tx = sum(v[0] for v in hours.values())
            secs = sum(v[2] for v in hours.values())
            worst = max(hours.items(), key=lambda kv: kv[1][0] / kv[1][2] if kv[1][2] else 0)
            item = {"name": name, "kind": kind, "tx_pct": pct(tx, secs),
                    "tx_peak_pct": pct(worst[1][0], worst[1][2]), "tx_peak_ts": worst[0],
                    "use_pct": None, "hours": len(hours)}
            if limit and item["tx_peak_pct"] is not None:
                item["use_pct"] = round(item["tx_peak_pct"] / limit * 100)
            return item

        gw = self.db.gateway_history(since)
        if gw:
            tx_g, rx_g = (lambda h: h.get("tx_air")), (lambda h: h.get("rx_air"))
            b = air_buckets(gw, tx_g, rx_g, bucket)
            out["points"] = [[k, pct(v[0] + v[1], v[2]), pct(v[0], v[2])] for k, v in sorted(b.items()) if v[2]]
            tot = [sum(v[i] for v in b.values()) for i in range(3)]
            out["busy_pct"], out["tx_pct"] = pct(tot[0] + tot[1], tot[2]), pct(tot[0], tot[2])
            last = air_buckets([h for h in gw if h["ts"] >= now - DAY - 3600], tx_g, rx_g, 3600)
            t24 = [sum(v[i] for k, v in last.items() if k >= now - DAY) for i in range(3)]
            out["busy_24h"] = pct(t24[0] + t24[1], t24[2])
            hours = air_buckets(gw, tx_g, rx_g, 3600)
            if hours:
                k, v = max(hours.items(), key=lambda kv: (kv[1][0] + kv[1][1]) / kv[1][2] if kv[1][2] else 0)
                out["peak"] = {"ts": k, "busy_pct": pct(v[0] + v[1], v[2])}
            r = radio(self._gw_name(), "gateway", gw, tx_g, rx_g)
            if r:
                out["radios"].append(r)
        dups = rx = 0
        for rep in self.db.repeaters():
            hist = self.db.repeater_history(rep["name"], since)
            r = radio(rep["name"], "ripetitore", hist, lambda h: h.get("airtime"), lambda h: h.get("rx_airtime"))
            if r:
                out["radios"].append(r)
            d, _ = counter_rates(hist, lambda h: None if h.get("flood_dups") is None else
                                 (h.get("flood_dups") or 0) + (h.get("direct_dups") or 0))
            n, _ = counter_rates(hist, lambda h: h.get("nb_recv"))
            if d is not None and n:
                dups, rx = dups + d, rx + n
        out["dups_pct"] = round(dups / rx * 100, 1) if rx else None
        out["radios"].sort(key=lambda x: -(x["tx_peak_pct"] or 0))
        return out

    # ---------- distanze
    def _positions(self, contacts=()):
        """Posizioni note: chiave -> (lat, lon) e nome -> chiave (dallo storico e dalla rubrica)."""
        pos, by_name, names = {}, {}, {}
        for r in self.db._all("SELECT key, name, lat, lon FROM nodes"):
            p = _pos(r["lat"], r["lon"])
            if p:
                pos[r["key"]] = p
            if r["name"]:
                by_name.setdefault(r["name"], r["key"])
                names[r["key"]] = r["name"]
        for c in contacts:
            k = (c.get("public_key") or "").lower()
            if not k:
                continue
            p = _pos(c.get("lat"), c.get("lon"))
            if p:
                pos[k] = p
            if c.get("name"):
                by_name[c["name"]] = k
                names.setdefault(k, c["name"])
        return pos, by_name, names

    @staticmethod
    def _resolve(prefix, keys):
        """Chiave che inizia col prefisso, None se nessuna o se il prefisso è ambiguo."""
        p = (prefix or "").lower()
        if not p:
            return None
        hit = [k for k in keys if k.startswith(p)]
        return hit[0] if len(hit) == 1 else None

    def distances(self, now, days=7, contacts=()):
        """Collegamenti radio con la loro lunghezza in km: nodi sentiti direttamente dal gateway,
        vicini dei ripetitori e tratti letti nei percorsi dei pacchetti. Servono le posizioni
        dei due capi (advert con la posizione o rubrica)."""
        since = now - days * DAY
        pos, by_name, names = self._positions(contacts)
        gw = self._gateway_pos()
        gw_key = self._gateway_key()
        gw_name = self._gw_name()
        keys = list(names) + [k for k in pos if k not in names]
        links = {}

        def add(a, b, kind, snr=None, n=None):
            if not a or not b or a == b:
                return
            pa = gw if a == "gw" else pos.get(a)
            pb = gw if b == "gw" else pos.get(b)
            if not pa or not pb:
                return
            pair = tuple(sorted((a, b)))
            cur = links.get(pair)
            if cur:   # lo stesso tratto da più fonti: tiene l'SNR misurato e somma i pacchetti
                if n:
                    cur["packets"] = (cur["packets"] or 0) + n
                if snr is not None and cur["snr"] is None:
                    cur["snr"], cur["kind"] = round(snr, 1), kind
                return
            label = lambda k: gw_name if k == "gw" else names.get(k) or k[:8]   # noqa: E731
            links[pair] = {"a": label(a), "b": label(b), "kind": kind, "km": round(km(*pa, *pb), 2),
                           "snr": round(snr, 1) if snr is not None else None, "packets": n}

        for r in self.db._all("SELECT key, AVG(snr) AS snr FROM node_adverts WHERE hops=0 AND ts >= ? GROUP BY key",
                              (since,)):
            add("gw", r["key"], "diretto", r["snr"])
        for r in self.db._all("SELECT repeater, prefix, AVG(snr) AS snr FROM link_history WHERE ts >= ? "
                              "GROUP BY repeater, prefix", (since,)):
            add(by_name.get(r["repeater"]), self._resolve(r["prefix"], keys), "vicini", r["snr"])
        for r in self.db.heard_links(since):
            ends = []
            for x in (r["a"], r["b"]):
                ends.append("gw" if x == "gw" or (gw_key and x == gw_key)
                            else x if len(x) >= 12 else self._resolve(x, keys))
            add(ends[0], ends[1], "pacchetti", None, r["n"])
        out = sorted(links.values(), key=lambda x: -x["km"])
        direct = [x for x in out if x["kind"] == "diretto"]
        return {"gateway": bool(gw), "links": out[:300], "with_pos": len(pos),
                "longest": out[0] if out else None, "longest_direct": direct[0] if direct else None}

    # ---------- dettaglio di un nodo
    def node_detail(self, key, days=30, contacts=()):
        """Tutto quello che il gateway sa di un nodo: segnale e salti nel tempo, advert al giorno,
        ore del giorno in cui si sente, silenzi, chi lo ritrasmette, distanza dal gateway."""
        key = (key or "").lower()
        row = self.db._one("SELECT * FROM nodes WHERE key=?", (key,))
        if not row:
            return None
        now = int(time.time())
        since = now - days * DAY
        ads = self.db._all("SELECT ts, hops, snr, rssi FROM node_adverts WHERE key=? AND ts >= ? ORDER BY ts",
                           (key, since))
        per_day = {d: 0 for d in _last_days(days)}
        hours = [0] * 24
        hops = {}
        for a in ads:
            d = _day(a["ts"])
            if d in per_day:
                per_day[d] += 1
            hours[time.localtime(a["ts"]).tm_hour] += 1
            if a["hops"] is not None:
                hops[a["hops"]] = hops.get(a["hops"], 0) + 1
        gaps = [b["ts"] - a["ts"] for a, b in zip(ads, ads[1:])]
        silence = None
        if gaps:
            i = max(range(len(gaps)), key=lambda j: gaps[j])
            silence = {"from": ads[i]["ts"], "to": ads[i + 1]["ts"], "secs": gaps[i]}
        median = sorted(gaps)[len(gaps) // 2] if gaps else None
        # il silenzio di adesso conta solo se è più lungo dei precedenti e di un intervallo normale tra advert
        if ads and now - ads[-1]["ts"] > max((silence or {}).get("secs", 0), 2 * (median or 0)):
            silence = {"from": ads[-1]["ts"], "to": None, "secs": now - ads[-1]["ts"]}
        pos, by_name, names = self._positions(contacts)
        keys = list(names) + [k for k in pos if k not in names]
        gw_name = self._gw_name()

        def label(x):
            if x == "gw" or x == self._gateway_key():
                return gw_name
            k = x if len(x) >= 12 else self._resolve(x, keys)
            return names.get(k) or (k[:8] if k else x)
        # chi lo sente: i tratti dei pacchetti che partono da lui (advert) e, per un ripetitore,
        # quelli che passano dal suo prefisso (con i prefissi corti possono essere ambigui)
        heard = {}
        prefixes = {key[:n] for n in (2, 4, 6)}
        ambiguous = any(k != key and k[:2] == key[:2] for k in keys if len(k) >= 12) if row["type"] == "ripetitore" else False
        for r in self.db.heard_links(since):
            for me_, other in ((r["a"], r["b"]), (r["b"], r["a"])):
                if me_ == key or (row["type"] == "ripetitore" and me_ in prefixes):
                    name = label(other)
                    cur = heard.setdefault(name, {"name": name, "packets": 0, "last_ts": 0, "via": "pacchetti"})
                    cur["packets"] += r["n"]
                    cur["last_ts"] = max(cur["last_ts"], r["last_ts"])
        nb = []
        for r in self.db._all("SELECT repeater, prefix, AVG(snr) AS snr, MAX(ts) AS ts, COUNT(*) AS n FROM link_history "
                              "WHERE ts >= ? GROUP BY repeater, prefix", (since,)):
            if row["name"] and r["repeater"] == row["name"]:
                nb.append({"name": label(r["prefix"]), "snr": round(r["snr"], 1) if r["snr"] is not None else None,
                           "dir": "sente", "last_ts": r["ts"]})
            elif key.startswith((r["prefix"] or "").lower() or "-"):
                nb.append({"name": r["repeater"], "snr": round(r["snr"], 1) if r["snr"] is not None else None,
                           "dir": "lo sente", "last_ts": r["ts"]})
        contact = next((c for c in contacts if (c.get("public_key") or "").lower() == key), None)
        gw = self._gateway_pos()
        p = _pos(row["lat"], row["lon"])
        dist = km(*gw, *p) if gw and p else None
        snrs = [a["snr"] for a in ads if a["snr"] is not None]
        return {
            "key": key, "name": row["name"], "type": row["type"], "first_seen": row["first_seen"],
            "last_seen": row["last_seen"], "adverts": row["adverts"], "lat": row["lat"], "lon": row["lon"],
            "dist_km": round(dist, 2) if dist is not None else None, "days": days, "generated": now,
            "adverts_p": len(ads), "hops": row["hops"], "snr": row["snr"], "rssi": row["rssi"],
            "snr_avg": round(_avg(snrs), 1) if snrs else None,
            "snr_min": min(snrs) if snrs else None, "snr_max": max(snrs) if snrs else None,
            "points": _thin([[a["ts"], a["snr"], a["rssi"], a["hops"]] for a in ads], 300),
            "per_day": [{"day": d, "n": n} for d, n in per_day.items()], "hours": hours,
            "hops_hist": [{"hops": h, "n": n} for h, n in sorted(hops.items())],
            "gap_median_s": median, "silence": silence,
            "heard": sorted(heard.values(), key=lambda x: -x["packets"])[:12], "heard_ambiguous": ambiguous,
            "neighbours": sorted(nb, key=lambda x: -(x["snr"] if x["snr"] is not None else -99)),
            "route": (contact or {}).get("path") or None, "in_contacts": bool(contact),
            "favorite": bool((contact or {}).get("favorite")),
        }

    # ---------- salute dei ripetitori
    HEALTH_WEIGHTS = {"avail": 35, "battery": 20, "links": 15, "noise": 10, "errors": 10, "reboots": 10}

    @staticmethod
    def _lin(v, bad, good):
        """0 al valore cattivo, 100 a quello buono, lineare in mezzo."""
        if v is None:
            return None
        f = (v - bad) / (good - bad)
        return round(max(0.0, min(1.0, f)) * 100)

    @staticmethod
    def reboots(hist):
        """Riavvii nello storico: l'uptime che torna indietro tra due letture."""
        return sum(1 for a, b in zip(hist, hist[1:])
                   if a.get("uptime") is not None and b.get("uptime") is not None and b["uptime"] < a["uptime"])

    def forecast(self, name, now, contacts=()):
        solar = getattr(self.core, "solar", None)
        if not solar:
            return None
        try:
            return solar.forecast(name, now, list(contacts) or None)
        except Exception as e:
            log.warning("Previsione solare di %s: %s", name, e)
            return None

    def health(self, now, contacts=(), avail=None, batt=None, compare=None, forecasts=None):
        """Voto da 0 a 100 per ripetitore: disponibilità, batteria (con la previsione del
        meteo se c'è), segnale con cui sente i vicini, rumore, errori e coda, riavvii.
        Le parti senza dati non contano: il voto si calcola sulle altre."""
        avail = {a["name"]: a for a in (avail if avail is not None else self.availability(now))}
        batt = {b["name"]: b for b in (batt if batt is not None else self.battery(now))}
        cmp_rows = {r["name"]: r for r in (compare if compare is not None else self.compare(now)) if r["kind"] == "ripetitore"}
        nb_snr = {}
        for r in self.db.neighbours():
            if r["snr"] is not None:
                nb_snr.setdefault(r["repeater"], []).append(r["snr"])
        out = []
        for rep in self.db.repeaters():
            name = rep["name"]
            a, b, c = avail.get(name) or {}, batt.get(name) or {}, cmp_rows.get(name) or {}
            f = (forecasts or {}).get(name) if forecasts is not None else self.forecast(name, now, contacts)
            parts, issues = [], []

            def add(key, label, score, value):
                if score is not None:
                    parts.append({"key": key, "label": label, "score": score, "value": value})

            pct = a.get("pct_7d")
            add("avail", "Disponibilità", round(pct) if pct is not None else None,
                f"{pct:.0f}% in 7 giorni" if pct is not None else None)
            if pct is not None and pct < 95:
                issues.append(f"risponde solo al {pct:.0f}% delle richieste")
            if b.get("volts"):
                dl = b.get("days_left")
                sc = 0 if dl == 0 else 30 if dl is not None and dl < 7 else 60 if dl is not None and dl < 30 \
                    else 80 if b.get("trend") == "giù" else 100
                val = f"{b['volts']:.2f} V"
                if f and not f.get("error") and f.get("below_day"):
                    sc = min(sc, 40)
                    issues.append(f"col meteo previsto scende sotto la soglia ({f['min_v']:.2f} V)")
                if dl == 0:
                    issues.append("batteria sotto la soglia")
                elif dl is not None and dl < 30:
                    issues.append(f"batteria alla soglia tra ~{dl:.0f} giorni")
                add("battery", "Batteria", sc, val)
            snrs = nb_snr.get(name)
            if snrs:
                avg = sum(snrs) / len(snrs)
                add("links", "Segnale dai vicini", self._lin(avg, -12, 6), f"SNR medio {avg:.1f} dB, {len(snrs)} vicini")
                if avg < -5:
                    issues.append(f"sente male i vicini (SNR medio {avg:.1f} dB)")
            elif c.get("snr") is not None:
                add("links", "Segnale", self._lin(c["snr"], -12, 6), f"SNR {c['snr']:.1f} dB")
            if c.get("noise") is not None:
                add("noise", "Rumore", self._lin(c["noise"], -92, -115), f"{c['noise']:.0f} dBm")
                if c["noise"] > -100:
                    issues.append(f"rumore di fondo alto ({c['noise']:.0f} dBm): possibile interferenza")
            if c.get("errors_h") is not None and c.get("rx_h"):
                ep = c["errors_h"] / (c["rx_h"] + c["errors_h"]) * 100
                sc = self._lin(ep, 10, 0)
                if c.get("queue_max") and c["queue_max"] >= 8:
                    sc = min(sc, 50)
                    issues.append(f"coda di trasmissione fino a {c['queue_max']}")
                add("errors", "Errori di ricezione", sc, f"{ep:.1f}% dei pacchetti")
                if ep >= 5:
                    issues.append(f"{ep:.0f}% di pacchetti ricevuti con errori")
            hist = self.db.repeater_history(name, now - 7 * DAY)
            if len(hist) >= 2:
                n = self.reboots(hist)
                add("reboots", "Riavvii", {0: 100, 1: 70, 2: 40}.get(n, 0),
                    "nessuno in 7 giorni" if not n else f"{n} in 7 giorni")
                if n:
                    issues.append(f"riavviato {n} volt{'a' if n == 1 else 'e'} in 7 giorni"
                                  + (" (cali di tensione?)" if b.get("solar") or (b.get("volts") or 9) < 3.6 else ""))
            if not parts:
                out.append({"name": name, "score": None, "grade": None, "parts": [], "issues": ["nessun dato ancora"]})
                continue
            w = sum(self.HEALTH_WEIGHTS[p["key"]] for p in parts)
            score = round(sum(p["score"] * self.HEALTH_WEIGHTS[p["key"]] for p in parts) / w)
            if a and not a.get("online") and a.get("polls_30d"):
                score = min(score, 30)
                issues.insert(0, "adesso non risponde")
            grade = "buono" if score >= 80 else "attenzione" if score >= 60 else "critico"
            out.append({"name": name, "score": score, "grade": grade, "parts": parts, "issues": issues})
        out.sort(key=lambda x: (x["score"] is None, x["score"] if x["score"] is not None else 0))
        return out

    # ---------- punti critici della rete
    def topology(self, now, contacts=()):
        from . import topology
        known = {}
        for r in self.db._all("SELECT key, name, type, last_seen FROM nodes"):
            known[r["key"]] = {"key": r["key"], "name": r["name"], "type": r["type"], "last": r["last_seen"]}
        for c in contacts:
            k = (c.get("public_key") or "").lower()
            if k:
                cur = known.get(k) or {"key": k, "last": 0}
                known[k] = {**cur, "name": c.get("name") or cur.get("name"), "type": c.get("type") or cur.get("type"),
                            "last": max(cur.get("last") or 0, c.get("last_advert") or 0)}
        direct = [r["key"] for r in self.db._all(
            "SELECT DISTINCT key FROM node_adverts WHERE hops=0 AND ts >= ?", (now - 7 * DAY,))]
        routes = []
        for t in self.db.trackers():
            r = self.db.last_route(t["id"])
            if r and r.get("path") and r.get("hops") and r["hops"] > 0:
                routes.append((t["label"], r["path"]))
        heard = [(r["a"], r["b"]) for r in self.db.heard_links(now - 7 * DAY)]
        g, usage, amb = topology.build(list(known.values()), self.db.neighbours(), list(contacts),
                                       self._gateway_key(), direct, routes, heard)
        return topology.summary(g, usage, amb)

    def _seed_if_empty(self, contacts):
        """Storico vuoto (appena installato o subito dopo un riavvio, prima che il ciclo legga la
        rubrica): i contatti già in mano entrano subito, così /rete e la pagina non dicono «nessun nodo»."""
        if contacts and not self.db._one("SELECT 1 AS n FROM nodes LIMIT 1"):
            self.sync_contacts(contacts)

    # ---------- testo per Telegram (/rete e pulsante 📶 Rete)
    def telegram_text(self, contacts=(), now=None):
        self._seed_if_empty(contacts)
        now = int(now or time.time())
        s = self.summary(now)
        nodes = self.nodes(now)
        lines = ["📶 Rete – ultime 24 ore"]
        if not s["nodes"]:
            lines.append("Nessun nodo ancora nello storico (rubrica del gateway vuota): si riempie man mano "
                         "che il gateway sente gli advert. I ripetitori qui sotto si interrogano a parte.")
        else:
            lines.append(f"Nodi attivi {s['active_24h']} ({s['active_7d']} in 7 giorni) · conosciuti {s['nodes']}")
            lines.append(f"Advert {s['adverts_24h']}" + (f" · pacchetti {s['packets_24h']}" if s["packets_24h"] is not None else ""))
            label = lambda n: n["name"] or n["key"][:8]   # noqa: E731

            def names(items, fmt=label, most=8):
                out = ", ".join(fmt(n) for n in items[:most])
                return out + (f" (+{len(items) - most})" if len(items) > most else "")
            new = sorted((n for n in nodes if n["new"]), key=lambda n: -n["first_seen"])
            if new:
                lines.append(f"\n🆕 Nuovi (7 giorni): {names(new)}")
            gone = sorted((n for n in nodes if now - 30 * DAY <= n["last_seen"] < now - s["gone_h"] * 3600),
                          key=lambda n: -n["last_seen"])
            if gone:
                def away(n):
                    h = (now - n["last_seen"]) / 3600
                    return f"{label(n)} ({h / 24:.0f} giorni)" if h >= 48 else f"{label(n)} ({h:.0f} ore)"
                lines.append(f"🔕 Spariti (zitti da più di {s['gone_h']} ore): {names(gone, away)}")
            active = sorted((n for n in nodes if n["adverts_7d"]), key=lambda n: -n["adverts_7d"])
            if active:
                lines.append("🏆 Più attivi (7 giorni): " + ", ".join(f"{label(n)} {n['adverts_7d']}" for n in active[:3]))
        avail_l, batt_l = self.availability(now), self.battery(now)
        avail = {a["name"]: a for a in avail_l}
        batt = {b["name"]: b for b in batt_l}
        forecasts = {name: self.forecast(name, now, contacts) for name in avail}
        health = {h["name"]: h for h in self.health(now, contacts, avail_l, batt_l, None, forecasts)}
        if avail:
            lines.append("\n📡 Ripetitori (salute · risposte negli ultimi 7 giorni · batteria)")
        for name, a in avail.items():
            b = batt.get(name) or {}
            h = health.get(name) or {}
            head = "🟢" if a["online"] else "🔴" if a["polls_30d"] else "⚪"
            parts = []
            if h.get("score") is not None:
                parts.append(f"{'💚' if h['grade'] == 'buono' else '🟡' if h['grade'] == 'attenzione' else '❗'} "
                             f"{h['score']}/100")
            parts.append(f"risponde {a['pct_7d']:.0f}%" if a["pct_7d"] is not None else "nessun dato")
            if b.get("volts"):
                v = f"🔋 {b['volts']:.2f} V"
                if b.get("trend") == "giù":
                    v += f", scende {-b['slope_mv_day']:.0f} mV/giorno"
                    if b.get("days_left") == 0:
                        v += " → sotto la soglia"
                    elif b.get("days_left") is not None:
                        v += (" → soglia tra oltre un anno" if b["days_left"] > 365
                              else f" → soglia tra ~{b['days_left']:.0f} giorni" if b["days_left"] >= 2
                              else f" → soglia tra ~{b['days_left'] * 24:.0f} ore")
                elif b.get("trend") == "su":
                    v += ", in carica"
                elif b.get("trend") == "stabile":
                    v += " stabile"
                if b.get("solar"):
                    v += " ☀️"
                parts.append(v)
            if not a["online"] and a["offline_since"]:
                h = (now - a["offline_since"]) / 3600
                parts.append(f"non risponde da {h / 24:.0f} giorni" if h >= 48 else f"non risponde da {max(1, round(h))} ore")
            lines.append(f"{head} {name} · " + " · ".join(parts))
            sol = self.core.solar.text_line(forecasts.get(name)) if getattr(self.core, "solar", None) else None
            if sol:
                lines.append(f"   {sol}")
            todo = [i for i in h.get("issues", []) if i != "nessun dato ancora"][:2]
            if todo and h.get("grade") != "buono":
                lines.append("   ↳ " + "; ".join(todo))
        try:
            topo = self.topology(now, contacts)
        except Exception as e:
            log.warning("Punti critici per Telegram: %s", e)
            topo = None
        if topo and topo["critical"]:
            lines.append("\n🧩 Punti critici (se cadono, restano isolati)")
            for x in topo["critical"][:4]:
                who = ", ".join(x["isolates"][:5]) + (f" (+{x['isolates_n'] - 5})" if x["isolates_n"] > 5 else "")
                lines.append(f"{x['name']}: {x['isolates_n']} nod{'o' if x['isolates_n'] == 1 else 'i'} – {who}")
        worse = [x for x in self.links(now, contacts) if x["delta"] is not None and x["delta"] <= -1][:5]
        if worse:
            lines.append("\n⚠️ Collegamenti peggiorati (rispetto alla settimana prima)")
            lines += [f"{x['from']} → {x['to']} {x['delta']:+.1f} dB (ora {x['last']:.1f} dB)" for x in worse]
        lines.append("\nGrafici e dettagli: pagina → Statistiche")
        return "\n".join(lines)

    # ---------- riepilogo settimanale (Telegram)
    def weekly(self, now, contacts=()):
        """Gli ultimi 7 giorni confrontati coi 7 prima: numeri per il riepilogo settimanale."""
        one = lambda sql, *a: (self.db._one(sql, a) or {}).get("n") or 0   # noqa: E731
        w0, w1 = now - 7 * DAY, now - 14 * DAY
        rx = self._rx_rows(w1)
        any_rx = bool(rx)
        st = self.alert_settings()
        cur = {"active": one("SELECT COUNT(DISTINCT key) AS n FROM node_adverts WHERE ts >= ?", w0),
               "new": one("SELECT COUNT(*) AS n FROM nodes WHERE first_seen >= ? AND seeded=0", w0),
               "adverts": one("SELECT COUNT(*) AS n FROM node_adverts WHERE ts >= ?", w0),
               "packets": sum(n for (h, _), n in rx.items() if h >= w0 - w0 % 3600) if any_rx else None}
        prev = {"active": one("SELECT COUNT(DISTINCT key) AS n FROM node_adverts WHERE ts >= ? AND ts < ?", w1, w0),
                "new": one("SELECT COUNT(*) AS n FROM nodes WHERE first_seen >= ? AND first_seen < ? AND seeded=0", w1, w0),
                "adverts": one("SELECT COUNT(*) AS n FROM node_adverts WHERE ts >= ? AND ts < ?", w1, w0),
                "packets": sum(n for (h, _), n in rx.items() if h < w0 - w0 % 3600) if any_rx else None}
        new_nodes = [r["name"] or r["key"][:8] for r in self.db._all(
            "SELECT key, name FROM nodes WHERE first_seen >= ? AND seeded=0 ORDER BY first_seen", (w0,))]
        gone = [r["name"] or r["key"][:8] for r in self.db._all(
            "SELECT key, name FROM nodes WHERE last_seen < ? AND last_seen >= ? ORDER BY last_seen DESC",
            (now - st["gone_h"] * 3600, w1))]
        return {"from": w0, "to": now, "cur": cur, "prev": prev, "new_nodes": new_nodes, "gone": gone,
                "availability": self.availability(now), "battery": self.battery(now),
                "channel": self.channel(now, 7), "links": self.links(now, contacts),
                "distances": self.distances(now, 7, contacts)}

    def weekly_text(self, contacts=(), now=None):
        self._seed_if_empty(contacts)
        now = int(now or time.time())
        w = self.weekly(now, contacts)
        c, p = w["cur"], w["prev"]
        fmt_d = lambda ts: datetime.fromtimestamp(ts).strftime("%d/%m")   # noqa: E731
        lines = [f"📅 Settimana della rete – dal {fmt_d(w['from'])} al {fmt_d(w['to'])}",
                 "(tra parentesi il confronto con la settimana prima)"]

        def delta(a, b, pct=True):
            if a is None or b is None:
                return ""
            d = a - b
            if not d:
                return " (=)"
            rel = f", {d / b * 100:+.0f}%" if pct and b else ""
            return f" ({'▲' if d > 0 else '▼'} {d:+d}{rel})"
        lines.append(f"\n📶 Nodi attivi {c['active']}{delta(c['active'], p['active'], False)} · "
                     f"nuovi {c['new']}{delta(c['new'], p['new'], False)} · spariti {len(w['gone'])}")
        lines.append(f"Advert {c['adverts']}{delta(c['adverts'], p['adverts'])}"
                     + (f" · pacchetti {c['packets']}{delta(c['packets'], p['packets'])}" if c["packets"] is not None else ""))
        if w["new_nodes"]:
            lines.append("🆕 Nuovi: " + ", ".join(w["new_nodes"][:10]) + (f" (+{len(w['new_nodes']) - 10})" if len(w["new_nodes"]) > 10 else ""))
        if w["gone"]:
            lines.append(f"🔕 Zitti da più di {self.alert_settings()['gone_h']} ore: " + ", ".join(w["gone"][:10])
                         + (f" (+{len(w['gone']) - 10})" if len(w["gone"]) > 10 else ""))
        ch = w["channel"]
        if ch["busy_pct"] is not None:
            line = f"\n📻 Canale occupato in media {ch['busy_pct']:.1f}%".replace(".", ",")
            if ch["peak"]:
                pk = datetime.fromtimestamp(ch["peak"]["ts"])
                line += f", ora peggiore {ch['peak']['busy_pct']:.1f}% ({WEEKDAYS_IT[pk.weekday()]} {pk:%H}:00)".replace(".", ",")
            lines.append(line)
        if ch["limit_pct"]:
            top = [r for r in ch["radios"] if r["use_pct"] is not None][:3]
            if top:
                lines.append(f"Trasmissione nell'ora peggiore (limite {ch['limit_pct']:g}%): "
                             + ", ".join(f"{r['name']} {r['tx_peak_pct']:.2f}%".replace(".", ",")
                                         + (" ⚠️" if r["use_pct"] >= 80 else "") for r in top))
        if ch["dups_pct"] is not None:
            lines.append(f"Duplicati scartati dai ripetitori: {ch['dups_pct']:.0f}% di quello che ricevono")
        batt = {b["name"]: b for b in w["battery"]}
        if w["availability"]:
            lines.append("\n📡 Ripetitori (risposte in 7 giorni · batteria)")
        for a in w["availability"]:
            b = batt.get(a["name"]) or {}
            pa, pp = a["pct_7d"], a["pct_prev_7d"]
            head = "🟢" if a["online"] else "🔴" if a["polls_30d"] else "⚪"
            part = f"{pa:.0f}%" if pa is not None else "nessun dato"
            if pa is not None and pp is not None and abs(pa - pp) >= 1:
                part += f" ({'▲' if pa > pp else '▼'} {pa - pp:+.0f} punti)"
            if b.get("volts"):
                part += f" · 🔋 {b['volts']:.2f} V"
                if b.get("trend") == "giù" and b.get("slope_mv_day"):
                    part += f" ({b['slope_mv_day']:+.0f} mV/giorno)"
            lines.append(f"{head} {a['name']}: {part}")
        worse = [x for x in w["links"] if x["delta"] is not None and x["delta"] <= -2][:4]
        if worse:
            lines.append("\n⚠️ Collegamenti peggiorati")
            lines += [f"{x['from']} → {x['to']} {x['delta']:+.1f} dB" for x in worse]
        lg = w["distances"]["longest"]
        if lg:
            lines.append(f"\n📏 Collegamento più lungo: {lg['a']} ↔ {lg['b']} {lg['km']:.1f} km".replace(".", ",")
                         + (f" (SNR {lg['snr']:.1f} dB)" if lg["snr"] is not None else ""))
        lines.append("\nGrafici e dettagli: pagina → Statistiche")
        return "\n".join(lines)

    def all(self, days=30, contacts=()):
        """Tutto per la pagina. Gira in un thread: la rubrica (che vive nella radio) va letta prima."""
        self._seed_if_empty(contacts)
        now = int(time.time())
        days = max(7, min(int(days), 90))
        avail, batt, cmp_rows = self.availability(now), self.battery(now), self.compare(now)
        forecasts = {b["name"]: self.forecast(b["name"], now, contacts) for b in batt}
        for b in batt:
            b["forecast"] = forecasts.get(b["name"])
        try:
            topo = self.topology(now, contacts)
        except Exception as e:
            log.exception("Punti critici della rete: %s", e)
            topo = None
        try:
            channel = self.channel(now, days)
        except Exception as e:
            log.exception("Occupazione del canale: %s", e)
            channel = None
        return {"generated": now, "days": days, "summary": self.summary(now), "nodes": self.nodes(now, days),
                "trend": self.trend(now, days), "availability": avail,
                "battery": batt, "compare": self.compare(now, days), "links": self.links(now, contacts),
                "health": self.health(now, contacts, avail, batt, cmp_rows, forecasts), "topology": topo,
                "channel": channel, "distances": self.distances(now, days, contacts),
                "alerts": self.alert_settings()}
