"""Ripetitori a pannello solare: previsione della batteria con il meteo (Open-Meteo).

Per ogni ripetitore che si ricarica col sole (la tensione sale di giorno e scende di notte)
si confronta, giorno per giorno, quanto è cambiata la batteria con l'irraggiamento solare
di quel giorno nella sua zona. Ne esce una regola semplice:

    variazione al giorno ≈ consumo (senza sole) + guadagno × irraggiamento

che, con l'irraggiamento previsto per i prossimi giorni, dice dove andrà la batteria e se
scenderà sotto la soglia. Con pochi giorni di storico si usa la variazione media.

Open-Meteo è gratuito e non chiede registrazione. Parte solo la posizione del ripetitore
arrotondata a 0,1° (circa 10 km), una volta ogni qualche ora; senza Internet resta l'ultima
previsione scaricata (fino a un giorno).
"""
import asyncio
import json
import logging
import time
from datetime import date, datetime, timedelta

log = logging.getLogger("meshwatch.solar")

API = "https://api.open-meteo.com/v1/forecast"
DAY = 86400
REFRESH_S = 3 * 3600        # ogni quanto si scarica la previsione di una zona
STALE_S = 24 * 3600         # oltre, la previsione salvata non si usa più
PAST_DAYS = 21              # storico del meteo per imparare la regola del ripetitore
FORECAST_DAYS = 7
SOLAR_SWING_MV = 80         # la tensione sale e scende di almeno 0,08 V al giorno: pannello solare
MIN_FIT_DAYS = 5            # giorni completi necessari per legare la batteria al meteo
ALERT_WITHIN_DAYS = 3       # avviso se la soglia arriva entro questi giorni
ALERT_EVERY_S = 2 * DAY     # e non più spesso di così per lo stesso ripetitore
WEEKDAYS = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]


def _v(x):
    return f"{x:.2f}".replace(".", ",")


def place_key(lat, lon):
    return f"{round(lat, 1):.1f},{round(lon, 1):.1f}"


def fit(pairs):
    """Retta variazione = a + b × irraggiamento sui giorni [(irr_kwh, delta_mv)].
    Ritorna (a, b, base): base "meteo" se il meteo spiega qualcosa, "media" altrimenti."""
    if not pairs:
        return None, None, None
    n = len(pairs)
    mx = sum(p[0] for p in pairs) / n
    my = sum(p[1] for p in pairs) / n
    den = sum((p[0] - mx) ** 2 for p in pairs)
    if n >= MIN_FIT_DAYS and den > 0.25:
        b = sum((p[0] - mx) * (p[1] - my) for p in pairs) / den
        if b > 0:   # più sole, più carica; il contrario è rumore delle misure
            return my - b * mx, b, "meteo"
    return my, 0.0, "media"


def day_label(d):
    dd = date.fromisoformat(d)
    today = date.today()
    if dd == today:
        return "oggi"
    if dd == today + timedelta(days=1):
        return "domani"
    return f"{WEEKDAYS[dd.weekday()]} {dd.day}"


class Solar:
    def __init__(self, core):
        self.core = core
        self.db = core.db
        self.cache = {}
        try:
            self.cache = json.loads(self.db.get("solar_cache") or "{}")
        except ValueError:
            self.cache = {}
        self.fetch = self._fetch     # sostituibile nei test

    # ---------- impostazioni (Gestione → Rete → Solare e meteo)
    def settings(self):
        return {"enabled": self.db.get("solar_forecast", "1") == "1",
                "alerts": self.db.get("solar_alert", "1") == "1"}

    def set_settings(self, enabled=None, alerts=None):
        if enabled is not None:
            self.db.set("solar_forecast", "1" if enabled else "0")
        if alerts is not None:
            self.db.set("solar_alert", "1" if alerts else "0")
        return self.settings()

    # ---------- dati del ripetitore
    def position(self, name, contacts=None):
        contacts = contacts if contacts is not None else (
            self.core.mesh.contacts() if getattr(self.core.mesh, "connected", False) else [])
        c = next((c for c in contacts if c.get("name") == name and c.get("lat") is not None), None)
        if c:
            return c["lat"], c["lon"]
        r = self.db._one("SELECT lat, lon FROM nodes WHERE name=? AND lat IS NOT NULL ORDER BY last_seen DESC LIMIT 1",
                         (name,))
        return (r["lat"], r["lon"]) if r else None

    def daily(self, name, now=None, days=PAST_DAYS):
        """{giorno: (sera, minimo, massimo, letture)} della tensione in mV. "sera" è l'ultima
        lettura del giorno se è dopo le 18, altrimenti None: da una sera all'altra c'è
        esattamente il bilancio di quel giorno (il sole di giorno, il consumo di notte)."""
        now = int(now or time.time())
        out = {}
        for r in self.db._all("SELECT ts, bat_mv FROM repeater_status WHERE name=? AND ok=1 AND bat_mv > 0 "
                              "AND ts >= ? ORDER BY ts", (name, now - days * DAY)):
            dt = datetime.fromtimestamp(r["ts"])
            out.setdefault(dt.strftime("%Y-%m-%d"), []).append((dt.hour, r["bat_mv"]))
        return {d: (v[-1][1] if v[-1][0] >= 18 else None, min(x[1] for x in v), max(x[1] for x in v), len(v))
                for d, v in out.items()}

    def is_solar(self, name, now=None, daily=None):
        daily = daily if daily is not None else self.daily(name, now, 14)
        today = date.today().isoformat()
        swings = sorted(v[2] - v[1] for d, v in daily.items() if d != today and v[3] >= 4)
        return bool(swings) and swings[len(swings) // 2] >= SOLAR_SWING_MV

    # ---------- meteo
    async def _fetch(self, lat, lon):
        import httpx
        params = {"latitude": round(lat, 1), "longitude": round(lon, 1),
                  "daily": "shortwave_radiation_sum,sunshine_duration", "timezone": "auto",
                  "past_days": PAST_DAYS, "forecast_days": FORECAST_DAYS}
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(API, params=params)
            r.raise_for_status()
            return r.json()

    def weather(self, lat, lon, now=None):
        """Meteo salvato della zona: {giorno: {irr_kwh, sun_h}} o None se manca o è troppo vecchio."""
        item = self.cache.get(place_key(lat, lon))
        now = now or time.time()
        if not item or now - item.get("ts", 0) > STALE_S:
            return None
        return item["days"]

    async def refresh_place(self, lat, lon, force=False):
        key = place_key(lat, lon)
        item = self.cache.get(key)
        if item and not force and time.time() - item.get("ts", 0) < REFRESH_S:
            return item["days"]
        try:
            data = await self.fetch(lat, lon)
            dly = data.get("daily") or {}
            days = {}
            for i, d in enumerate(dly.get("time") or []):
                mj = (dly.get("shortwave_radiation_sum") or [None] * (i + 1))[i]
                sun = (dly.get("sunshine_duration") or [None] * (i + 1))[i]
                if mj is None:
                    continue
                days[d] = {"irr_kwh": round(mj / 3.6, 2), "sun_h": round(sun / 3600, 1) if sun is not None else None}
            if not days:
                raise ValueError("risposta senza irraggiamento")
        except Exception as e:
            log.info("Meteo non scaricato per %s: %s", key, e)
            return item["days"] if item and time.time() - item.get("ts", 0) <= STALE_S else None
        self.cache[key] = {"ts": int(time.time()), "days": days}
        # le zone non più usate da nessun ripetitore escono dopo un giorno
        self.cache = {k: v for k, v in self.cache.items() if time.time() - v.get("ts", 0) <= STALE_S or k == key}
        self.db.set("solar_cache", json.dumps(self.cache))
        return days

    # ---------- previsione
    def forecast(self, name, now=None, contacts=None, threshold_v=None):
        """Previsione della batteria con il meteo già scaricato (nessuna richiesta in rete).
        None se il ripetitore non ha pannello solare, posizione o meteo."""
        if not self.settings()["enabled"]:
            return None
        now = int(now or time.time())
        daily = self.daily(name, now)
        if not daily or not self.is_solar(name, now, {d: v for d, v in daily.items()
                                                     if d >= (date.today() - timedelta(days=14)).isoformat()}):
            return None
        pos = self.position(name, contacts)
        if not pos:
            return {"name": name, "solar": True, "error": "posizione del ripetitore sconosciuta"}
        weather = self.weather(*pos, now=now)
        if not weather:
            return {"name": name, "solar": True, "error": "previsione del meteo non ancora scaricata"}
        thr = threshold_v if threshold_v is not None else (self.core.cfg.get("repeater_low_battery_v") or 3.4)
        today = date.today().isoformat()
        ordered = sorted(daily)
        pairs = []
        for prev, cur in zip(ordered, ordered[1:]):
            if cur == today:
                continue   # la sera di oggi non è ancora arrivata
            if (date.fromisoformat(cur) - date.fromisoformat(prev)).days != 1 or cur not in weather:
                continue
            if daily[cur][0] is None or daily[prev][0] is None:
                continue
            pairs.append((weather[cur]["irr_kwh"], daily[cur][0] - daily[prev][0]))
        a, b, basis = fit(pairs)
        last = self.db._one("SELECT ts, bat_mv FROM repeater_status WHERE name=? AND ok=1 AND bat_mv > 0 "
                            "ORDER BY ts DESC LIMIT 1", (name,))
        full = max(v[2] for v in daily.values())
        out = {"name": name, "solar": True, "basis": basis, "fit_days": len(pairs), "threshold_v": thr,
               "a_mv": round(a, 1) if a is not None else None, "b_mv_kwh": round(b, 1) if b is not None else None,
               "volts": last["bat_mv"] / 1000 if last else None, "days": [], "min_v": None, "below_day": None,
               "autonomy_days": None, "fetched": self.cache.get(place_key(*pos), {}).get("ts")}
        future = [d for d in sorted(weather) if d >= today][:FORECAST_DAYS]
        out["past"] = [{"day": d, "irr_kwh": weather[d]["irr_kwh"]} for d in sorted(weather) if d < today][-14:]
        if a is None or not last:
            out["days"] = [{"day": d, "irr_kwh": weather[d]["irr_kwh"], "sun_h": weather[d]["sun_h"], "volts": None}
                           for d in future]
            out["error"] = "pochi giorni di storico della batteria"
            return out
        # Si parte dall'ultima sera misurata: la regola è imparata da sera a sera, e di giorno l'ultima
        # lettura è gonfiata dalla carica del pannello (partendo da lì la previsione era più ottimista
        # di giorno che di notte). Senza una sera recente si parte dall'ultima lettura.
        evenings = [d for d in ordered if daily[d][0] is not None and d <= today]
        base = evenings[-1] if evenings else None
        if base and (date.fromisoformat(today) - date.fromisoformat(base)).days <= 3:
            v = daily[base][0]
            gap = date.fromisoformat(base) + timedelta(days=1)
            while gap.isoformat() < today:   # sere mancanti tra quella misurata e oggi: col sole già noto
                w = weather.get(gap.isoformat())
                v += a + b * (w["irr_kwh"] if w else 0)
                gap += timedelta(days=1)
        else:
            base, v = None, last["bat_mv"]
        lows = []
        for d in future:
            w = weather[d]
            if d == today and base == today:
                pass   # la sera di oggi è già misurata
            elif d == today and base is None:
                # oggi: resta la parte di giornata non ancora passata
                left = max(0.0, 1 - (now - datetime.now().replace(hour=0, minute=0, second=0).timestamp()) / DAY)
                v = v + (a + b * w["irr_kwh"]) * left
            else:
                v = v + a + b * w["irr_kwh"]
            v = max(0, min(v, full))
            lows.append(v)
            out["days"].append({"day": d, "irr_kwh": w["irr_kwh"], "sun_h": w["sun_h"], "volts": round(v / 1000, 3)})
            if out["below_day"] is None and v < thr * 1000:
                out["below_day"] = d
        out["min_v"] = round(min(lows) / 1000, 3) if lows else None
        if a < 0:
            out["autonomy_days"] = round(max(0, last["bat_mv"] - thr * 1000) / -a, 1)
        return out

    def text_line(self, f):
        """Riga per Telegram: ☀️ prossimi giorni e minima prevista."""
        if not f or f.get("error") or not f.get("days"):
            return None
        irr = " · ".join(f"{day_label(x['day'])} {x['irr_kwh']:.1f}".replace(".", ",") for x in f["days"][:4])
        s = f"☀️ sole previsto (kWh/m²): {irr}"
        if f.get("min_v") is not None:
            s += f" → minima {_v(f['min_v'])} V"
            if f.get("below_day"):
                s += f", sotto la soglia {day_label(f['below_day'])} ⚠️"
        return s

    # ---------- ciclo: scarica il meteo e avvisa
    async def tick(self, now=None):
        if not self.settings()["enabled"]:
            return []
        now = int(now or time.time())
        contacts = self.core.mesh.contacts() if getattr(self.core.mesh, "connected", False) else []
        alerts = []
        for rep in self.db.repeaters():
            name = rep["name"]
            if not self.is_solar(name, now):
                continue
            pos = self.position(name, contacts)
            if not pos:
                continue
            await self.refresh_place(*pos)
            f = self.forecast(name, now, contacts)
            if not f or f.get("error") or not f.get("below_day") or not self.settings()["alerts"]:
                continue
            if f["volts"] is not None and f["volts"] < f["threshold_v"]:
                continue   # già sotto la soglia: c'è l'avviso di batteria bassa
            if (date.fromisoformat(f["below_day"]) - date.today()).days > ALERT_WITHIN_DAYS:
                continue
            key = f"solar_alert_ts:{name}"
            if now - int(self.db.get(key) or 0) < ALERT_EVERY_S:
                continue
            self.db.set(key, now)
            irr = ", ".join(f"{day_label(x['day'])} {x['irr_kwh']:.1f}" for x in f["days"][:4]).replace(".", ",")
            text = (f"⛅ {name}: con il meteo dei prossimi giorni la batteria potrebbe scendere sotto la soglia "
                    f"di {_v(f['threshold_v'])} V {day_label(f['below_day'])} (minima prevista {_v(f['min_v'])} V, "
                    f"ora {_v(f['volts'])} V).\nSole previsto in kWh/m²: {irr}.")
            alerts.append(text)
            await self.core.notify(text, [("rep", name), ("chart", "rep", name, "solar")])
        return alerts

    async def loop(self, first_delay=300, every=3600):
        await asyncio.sleep(first_delay)
        while True:
            try:
                await self.tick()
            except Exception as e:
                log.exception("Previsione solare: %s", e)
            await asyncio.sleep(every)
