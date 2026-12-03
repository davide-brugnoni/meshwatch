"""Test di grafici su Telegram, grafico negli avvisi, previsione solare col meteo, salute dei
ripetitori, punti critici della rete e pulizia della rubrica, con radio simulata.
Esecuzione:  python tests/test_graphs.py
"""
import asyncio
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from meshwatch import charts, graphs, topology  # noqa: E402
from meshwatch.auth import Auth  # noqa: E402
from meshwatch.core import Core  # noqa: E402
from meshwatch.db import DB  # noqa: E402
from meshwatch.solar import fit  # noqa: E402
from meshwatch.web import create_app  # noqa: E402
from tests.test_chat import ALICE, REP, REP2, ChatMesh, contact  # noqa: E402

PNG = b"\x89PNG"
DAY = 86400
run = asyncio.run


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


def setup():
    db = DB(os.path.join(tempfile.mkdtemp(), "t.db"))
    mesh = ChatMesh()
    core = Core({"repeater_low_battery_v": 3.4}, db, mesh)
    return db, mesh, core


def solar_history(db, name, now, days=12, sun=None):
    """Batteria di un ripetitore solare: sale di giorno, scende di notte; il bilancio del giorno
    dipende dal sole (sun: giorno -> kWh/m²). Ritorna l'irraggiamento usato per ogni giorno."""
    sun = sun or {}
    used = {}
    mv = 3900.0
    start = datetime.fromtimestamp(now - days * DAY).replace(hour=0, minute=0, second=0, microsecond=0)
    for d in range(days + 1):
        day = start + timedelta(days=d)
        irr = sun.get(day.date().isoformat(), 1.0 + (d % 4))   # 1, 2, 3, 4 kWh/m²
        used[day.date().isoformat()] = irr
        delta = -60 + 30 * irr                               # consumo 60 mV, 30 mV per kWh/m²
        for h in range(24):
            ts = day.timestamp() + h * 3600
            if ts > now:
                break
            swing = 120 if 9 <= h <= 16 else -60 if h >= 20 or h < 6 else 0   # su e giù ogni giorno
            db._exec("INSERT INTO repeater_status (ts, name, ok, bat_mv, uptime, noise, snr, rssi) VALUES (?,?,?,?,?,?,?,?)",
                     (int(ts), name, 1, int(mv + swing + delta * h / 24), 1000 + d * DAY + h * 3600, -112, 6.0, -80))
        mv += delta
    return used


def weather_json(days_back=21, days_fwd=7, future=None):
    today = date.today()
    times, irr, sun = [], [], []
    for i in range(-days_back, days_fwd):
        d = today + timedelta(days=i)
        times.append(d.isoformat())
        k = (future or {}).get(i, 1.0 + ((d - (today - timedelta(days=60))).days % 4))
        irr.append(k * 3.6)
        sun.append(k * 3600)
    return {"daily": {"time": times, "shortwave_radiation_sum": irr, "sunshine_duration": sun}}


def test_charts():
    if not charts.available():
        print("Pillow assente: grafici saltati")
        return
    now = int(time.time())
    pts = [(now - i * 600, 3.9 - i * 0.001) for i in range(150)][::-1]
    png = charts.time_chart("Prova", [
        {"title": "Batteria", "unit": "V", "threshold": (3.4, "soglia 3,40 V"), "note": "ora 3,90 V",
         "series": [{"name": "Batteria", "points": pts, "mark_last": True},
                    {"name": "Previsione", "points": [(now, 3.9), (now + DAY, 3.7)], "dashed": True}]},
        {"title": "Traffico", "unit": "pacchetti/h", "zero": True,
         "series": [{"name": "Ricevuti", "kind": "bar", "step": 3600, "points": [(now - h * 3600, h * 3) for h in range(24)]}]},
        {"title": "Vuoto", "series": []},
    ], now - DAY, now + DAY, "ultime 24 ore", now=now)
    check(png[:4] == PNG and len(png) > 5000, "grafico a più pannelli, con soglia, previsione e pannello vuoto")
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(png))
    check(im.width == 1200 and im.height > 700, "immagine larga 1200 px, un pannello sotto l'altro")
    check(charts.fmt_num(1234.5, 1) == "1.234,5" and charts.fmt_num(None) == "—", "numeri all'italiana")
    check(len(charts._segments([(0, 1), (100, 1), (100000, 1)], 3600)) == 2, "la linea si interrompe dove mancano i dati")
    ticks = charts._x_ticks(now - 7 * DAY, now)
    check(4 <= len(ticks) <= 8 and all(t[2] for t in ticks), "asse di una settimana: un'etichetta al giorno")


def test_graphs_data():
    db, mesh, core = setup()
    now = int(time.time())
    db.set_repeater("Rip-Monte", "pw")
    for i in range(48):
        db._exec("INSERT INTO repeater_status (ts, name, ok, bat_mv, uptime, noise, snr, rssi, nb_recv, nb_sent, "
                 "flood_dups, direct_dups) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (now - (47 - i) * 3600, "Rip-Monte", 1, 3900 - i * 2, 1000 + i * 3600, -110, 5.5, -90,
                  100 * i, 40 * i, 3 * i, i))
    rx = graphs.rates(db.repeater_history("Rip-Monte", now - DAY * 3), "nb_recv")
    check(rx and abs(rx[0][1] - 100) < 0.01, "traffico: pacchetti all'ora dal contatore")
    hist = [{"ts": 0, "nb_recv": 500, "uptime": 9000}, {"ts": 3600, "nb_recv": 20, "uptime": 100},
            {"ts": 7200, "nb_recv": 120, "uptime": 3700}]
    check(graphs.rates(hist, "nb_recv") == [(5400.0, 100.0)], "dopo un riavvio quel tratto si salta")
    if not charts.available():
        return
    title, png = graphs.repeater(core, "Rip-Monte", 1, now)
    check(title == "📡 Rip-Monte" and png[:4] == PNG, "grafico del ripetitore")
    _t, png7 = graphs.repeater(core, "Rip-Monte", 7, now)
    check(png7[:4] == PNG, "grafico del ripetitore su 7 giorni")
    db.set_repeater("Muto", "")
    check(graphs.repeater(core, "Muto", 1, now)[1] is None, "ripetitore senza dati: niente immagine")
    tid = db.add_tracker(contact="Alice", label="Escursionista", low_battery_v=3.5)
    for i in range(10):
        db._exec("INSERT INTO positions (ts, lat, lon, alt, batt_v, tracker_id) VALUES (?,?,?,?,?,?)",
                 (now - i * 1800, 45, 9, 0, 3.8 - i * 0.01, tid))
        db._exec("INSERT INTO tracker_polls (ts, ok, tracker_id) VALUES (?,?,?)", (now - i * 1800, i % 3 != 0, tid))
        db.add_sensor_readings(tid, [{"type": "temperature", "channel": 2, "value": 20 + i}], ts=now - i * 1800)
    check(graphs.tracker(core, tid, 1, now)[1][:4] == PNG, "grafico del dispositivo: batteria, richieste, sensori")
    db.add_gateway_stats({"noise_floor": -112, "recv": 10, "sent": 5, "tx_air_secs": 1, "rx_air_secs": 2, "uptime": 100})
    db._exec("UPDATE gateway_stats SET ts = ts - 3600")
    db.add_gateway_stats({"noise_floor": -110, "recv": 70, "sent": 25, "tx_air_secs": 30, "rx_air_secs": 80, "uptime": 3700})
    check(graphs.gateway(core, 1, now)[1][:4] == PNG, "grafico del gateway")
    core.netstats.record_advert(ALICE, name="Alice", type="companion", adv_ts=1, hops=1, now=now - 3600)
    db._exec("INSERT INTO rx_hourly VALUES (?,?,?)", (now - now % 3600, 4, 12))
    check(graphs.network(core, 1, now)[1][:4] == PNG and graphs.network(core, 7, now)[1][:4] == PNG,
          "grafico della rete, per ora e per giorno")
    # grafici degli avvisi
    check(graphs.alert_chart(core, ("rep", "Rip-Monte"), now)[:4] == PNG, "avviso del ripetitore con grafico")
    check(graphs.alert_chart(core, ("trk", tid), now)[:4] == PNG, "avviso batteria del dispositivo con grafico")
    check(graphs.alert_chart(core, ("sens", tid, "temperature", 2, 25.0), now)[:4] == PNG, "avviso del sensore con soglia")
    check(graphs.alert_chart(core, ("trk", 999), now) is None, "dispositivo eliminato: nessun grafico")
    # cosa si può scegliere con /grafico
    kinds = [k for k, _i, _l in graphs.targets(core)]
    check(kinds.count("r") == 2 and "g" in kinds and "t" in kinds and kinds[-1] == "n", "menu di /grafico")
    check(graphs.find(core, "rip-m") == ("r", "Rip-Monte") and graphs.find(core, "rete") == ("n", "rete")
          and graphs.find(core, "escurs") == ("t", str(tid)) and graphs.find(core, "boh") is None,
          "/grafico nome: ripetitore, rete, dispositivo")


class TgChat:
    def __init__(self, cid=1):
        self.id, self.type = cid, "private"
        self.sent, self.photos, self.kbs = [], [], []

    async def send_message(self, text, reply_markup=None, **kw):
        self.sent.append(text)
        self.kbs.append(reply_markup)

    async def send_photo(self, photo, caption="", reply_markup=None, **kw):
        self.photos.append((photo, caption))
        self.kbs.append(reply_markup)

    async def send_action(self, action):
        pass


class TgUpdate:
    def __init__(self, chat):
        from datetime import timezone
        self.effective_chat = chat
        self.effective_user = SimpleNamespace(id=chat.id)
        chat_ref = chat

        class Msg:
            date = datetime.now(timezone.utc)

            async def reply_text(self, text, reply_markup=None, **kw):
                chat_ref.sent.append(text)
                chat_ref.kbs.append(reply_markup)
        self.effective_message = self.message = Msg()


def test_bot_charts():
    from meshwatch.bot import Bot
    db, mesh, core = setup()
    now = int(time.time())
    db.set_repeater("Rip-Monte", "pw")
    for i in range(30):
        db._exec("INSERT INTO repeater_status (ts, name, ok, bat_mv, uptime, noise) VALUES (?,?,?,?,?,?)",
                 (now - i * 3000, "Rip-Monte", 1, 3600 - i, 90000 - i * 3000, -108))
    bot = Bot({"token": "123456:TEST", "allowed_chat_ids": [1, 2], "admin_chat_ids": [1]}, core)
    datas = lambda kb: [b.callback_data for row in kb.inline_keyboard for b in row] if kb else []   # noqa: E731
    chat = TgChat(1)
    run(bot.chart_cmd(TgUpdate(chat), SimpleNamespace(args=[])))
    check("Di cosa vuoi il grafico" in chat.sent[-1] and "g:r:1:Rip-Monte" in datas(chat.kbs[-1])
          and "g:n:1:rete" in datas(chat.kbs[-1]), "/grafico senza nome: pulsanti per scegliere")
    if not charts.available():
        return
    run(bot.chart_cmd(TgUpdate(chat), SimpleNamespace(args=["Rip-Monte", "7"])))
    check(chat.photos and chat.photos[-1][0][:4] == PNG and "ultimi 7 giorni" in chat.photos[-1][1],
          "/grafico Rip-Monte 7: immagine della settimana")
    check(datas(chat.kbs[-1]) == ["g:r:1:Rip-Monte", "g:r:30:Rip-Monte", "g:menu:1:"],
          "sotto il grafico: gli altri periodi e Altri grafici")

    class Q:
        def __init__(self, data):
            self.data, self.message, self.from_user = data, SimpleNamespace(chat=chat), SimpleNamespace(id=1)

        async def answer(self):
            pass
    n = len(chat.photos)
    run(bot.on_button(SimpleNamespace(callback_query=Q("g:r:30:Rip-Monte")), None))
    check(len(chat.photos) == n + 1 and "ultimi 30 giorni" in chat.photos[-1][1], "pulsante 30 giorni")
    viewer = TgChat(2)
    q = Q("g:n:1:rete")
    q.message = SimpleNamespace(chat=viewer)
    q.from_user = SimpleNamespace(id=2)
    run(bot.on_button(SimpleNamespace(callback_query=q), None))
    check(viewer.photos or viewer.sent, "anche una chat viewer vede i grafici")
    run(bot.send_chart(chat, "r", "Rip-Mo", 1))
    check("Rip-Monte" in chat.photos[-1][1], "nome troncato nel pulsante: ritrovato dall'inizio")

    # avvisi: con il grafico arrivano come foto, i pulsanti restano
    sent = []

    class FakeTg:
        async def send_message(self, cid, text, reply_markup=None, **kw):
            sent.append(("msg", cid, text, datas(reply_markup)))

        async def send_photo(self, cid, photo, caption="", reply_markup=None, **kw):
            sent.append(("photo", cid, caption, datas(reply_markup), photo[:4]))
    bot.app = SimpleNamespace(bot=FakeTg())
    run(bot.broadcast("🔋 Batteria bassa sul ripetitore Rip-Monte: 3.36 V", [("rep", "Rip-Monte"), ("chart", "rep", "Rip-Monte")]))
    by = {s[1]: s for s in sent}
    check(by[1][0] == "photo" and by[1][4] == PNG and by[1][3] == ["rep:Rip-Monte"] and by[2][3] == [],
          "avviso con grafico: foto con il testo, pulsante solo per l'admin")
    sent.clear()
    db.set("tg_alert_charts", "0")
    run(bot.broadcast("🔋 Batteria bassa", [("chart", "rep", "Rip-Monte")]))
    check(all(s[0] == "msg" for s in sent), "grafico negli avvisi spento: solo testo")
    db.set("tg_alert_charts", "1")
    sent.clear()
    run(bot.broadcast("📡 Muto", [("chart", "rep", "NonEsiste")]))
    check(all(s[0] == "msg" for s in sent), "grafico non disponibile: l'avviso parte comunque in testo")
    # gli avvisi veri del core chiedono il grafico
    got = []

    async def collect(text, actions=None):
        got.append(actions)
    core.notifiers[:] = [collect]
    run(core._repeater_alerts("Rip-Monte", {"bat": 3300}))
    check(got and ("chart", "rep", "Rip-Monte") in got[-1], "batteria bassa del ripetitore: chiede il grafico")


def test_solar():
    a, b, basis = fit([(1, -30), (2, 0), (3, 30), (4, 60), (1, -30), (2, 0)])
    check(basis == "meteo" and abs(a + 60) < 0.01 and abs(b - 30) < 0.01, "regola: consumo 60 mV, 30 mV per kWh/m²")
    check(fit([(2, -10), (2, -20)])[2] == "media", "pochi giorni: variazione media")
    check(fit([])[0] is None, "nessun giorno: nessuna regola")
    db, mesh, core = setup()
    now = int(time.time())
    db.set_repeater("Rip-Monte", "pw")
    sun = {}
    today = date.today()
    for i in range(-21, 1):
        d = today + timedelta(days=i)
        sun[d.isoformat()] = 1.0 + ((d - (today - timedelta(days=60))).days % 4)
    solar_history(db, "Rip-Monte", now, 14, sun)
    s = core.solar
    check(s.is_solar("Rip-Monte", now), "riconosciuto il pannello solare (sale e scende ogni giorno)")
    check(s.forecast("Rip-Monte", now)["error"].startswith("previsione del meteo"), "senza meteo: lo dice")
    calls = []

    async def fake_fetch(lat, lon):
        calls.append((lat, lon))
        return weather_json(future={1: 0.2, 2: 0.2, 3: 0.2, 4: 0.2, 5: 0.2, 6: 0.2})
    s.fetch = fake_fetch
    days = run(s.refresh_place(45.1, 9.1))
    check(days and calls == [(45.1, 9.1)], "meteo scaricato per la zona del ripetitore")
    run(s.refresh_place(45.12, 9.08))
    check(len(calls) == 1, "zona già scaricata da poco (arrotondata a 0,1°): niente nuova richiesta")
    f = s.forecast("Rip-Monte", now)
    check(f["basis"] == "meteo" and f["fit_days"] >= 5 and abs(f["b_mv_kwh"] - 30) < 6 and abs(f["a_mv"] + 60) < 12,
          f"regola imparata dallo storico: {f['a_mv']} mV + {f['b_mv_kwh']} mV per kWh/m²")
    check(len(f["days"]) == 7 and f["days"][1]["volts"] < f["days"][0]["volts"], "una settimana di previsione, giù col brutto tempo")
    check(f["autonomy_days"] and f["autonomy_days"] > 0, "autonomia senza sole")
    line = s.text_line(f)
    check(line.startswith("☀️ sole previsto") and "domani 0,2" in line, "riga per /rete")
    # avviso: con una settimana di nuvole la batteria scende sotto la soglia
    db._exec("UPDATE repeater_status SET bat_mv = bat_mv - 600 WHERE name='Rip-Monte'")
    notes = []

    async def collect(text, actions=None):
        notes.append((text, actions))
    core.notifiers[:] = [collect]
    alerts = run(s.tick(now))
    f2 = s.forecast("Rip-Monte", now)
    check(f2["below_day"] and alerts and "sotto la soglia" in notes[-1][0] and ("chart", "rep", "Rip-Monte", "solar") in notes[-1][1],
          "avviso col meteo: la batteria scenderà sotto la soglia, con grafico")
    check(not run(s.tick(now + 3600)), "l'avviso non si ripete subito")
    if charts.available():
        check(graphs.alert_chart(core, ("rep", "Rip-Monte", "solar"), now)[:4] == PNG, "grafico batteria + sole")
        _t, png = graphs.repeater(core, "Rip-Monte", 7, now)
        check(png[:4] == PNG, "grafico del ripetitore solare con la previsione")
    s.set_settings(enabled=False)
    check(s.forecast("Rip-Monte", now) is None and run(s.tick(now)) == [], "previsione spenta")
    s.set_settings(enabled=True)
    # Open-Meteo irraggiungibile: resta l'ultima previsione
    async def broken(lat, lon):
        raise OSError("rete giù")
    s.fetch = broken
    check(run(s.refresh_place(45.1, 9.1, force=True)) is not None, "senza Internet resta il meteo già scaricato")
    st = core.netstats.all(30, mesh.contacts())
    b = next(x for x in st["battery"] if x["name"] == "Rip-Monte")
    check(b["forecast"] and b["forecast"]["days"], "pagina Statistiche: previsione nella batteria")


def test_health():
    db, mesh, core = setup()
    now = int(time.time())
    db.set_repeater("Buono", "pw")
    db.set_repeater("Malato", "pw")
    for i in range(48):
        ts = now - (47 - i) * 3600
        db._exec("INSERT INTO repeater_status (ts, name, ok, bat_mv, uptime, noise, snr, nb_recv, recv_errors) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (ts, "Buono", 1, 4100, 100000 + i * 3600, -115, 8.0, 100 * i, 0))
        up = (i % 12) * 3600 + 60     # riavviato ogni 12 ore
        db._exec("INSERT INTO repeater_status (ts, name, ok, bat_mv, uptime, noise, snr, nb_recv, recv_errors) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (ts, "Malato", 1 if i % 2 else 0, 3500 - i * 4, up, -95, -8.0,
                                               50 * i, 10 * i))
    db.set_neighbours("Buono", [{"prefix": REP2[:8], "snr": 7.0}])
    db.set_neighbours("Malato", [{"prefix": REP[:8], "snr": -9.0}])
    h = {x["name"]: x for x in core.netstats.health(now)}
    check(h["Buono"]["score"] >= 90 and h["Buono"]["grade"] == "buono", f"ripetitore sano: {h['Buono']['score']}/100")
    check(h["Malato"]["score"] < 60 and h["Malato"]["grade"] == "critico", f"ripetitore malato: {h['Malato']['score']}/100")
    iss = " ".join(h["Malato"]["issues"])
    check("risponde solo" in iss and "riavviato" in iss and "rumore" in iss and "vicini" in iss,
          "problemi spiegati: risposte perse, riavvii, rumore, segnale")
    check(core.netstats.health(now)[0]["name"] == "Malato", "il più malato per primo")
    check(core.netstats.reboots([{"uptime": 10}, {"uptime": 5}, {"uptime": 50}, {"uptime": 1}]) == 2, "conta i riavvii")
    t = core.netstats.telegram_text(mesh.contacts(), now=now)
    check("❗" in t and "/100" in t and "↳" in t, "/rete: voto e problemi del ripetitore")


def test_topology():
    # gateway – A – B – D, gateway – C: A è critico (isola B e D), B isola D
    g = topology.Graph()
    for a, b in (("gw", "A"), ("A", "B"), ("B", "D"), ("gw", "C")):
        g.link(a, b)
    for n in "ABCD":
        g.node(n, n, "ripetitore")
    crit = topology.critical(g)
    check([x["name"] for x in crit] == ["A", "B"] and crit[0]["isolates"] == ["B", "D"], "punti di articolazione")
    g.link("C", "B")   # anello: niente più punti critici tranne B verso D
    check([x["name"] for x in topology.critical(g)] == ["B"], "con un percorso alternativo A non è più critico")
    # dal database: vicini dei ripetitori e percorsi della rubrica
    db, mesh, core = setup()
    now = int(time.time())
    far = "f6" * 32
    mesh.raw[far] = contact(far, "Lontano", 1, hops=2)
    mesh.raw[far]["out_path"] = REP[:2] + REP2[:2]
    mesh.raw[far]["out_path_hash_mode"] = 0
    mesh.raw[REP2]["out_path"] = REP[:2]
    mesh.raw[REP2]["out_path_hash_mode"] = 0
    db.set_repeater("Rip-Monte", "pw")
    db.set_neighbours("Rip-Monte", [{"prefix": REP2[:8], "snr": 5.0}])
    topo = core.netstats.topology(now, mesh.contacts())
    names = {x["name"]: x for x in topo["critical"]}
    check("Rip-Monte" in names and "Lontano" in names["Rip-Monte"]["isolates"]
          and "Rip-Valle" in names["Rip-Monte"]["isolates"], f"Rip-Monte è critico: {topo['critical']}")
    check(names["Rip-Monte"]["routes_n"] >= 2, "conta i percorsi della rubrica che passano dal ripetitore")
    check(topo["nodes"] >= 3 and topo["links"] >= 3, "nodi e collegamenti del grafo")
    t = core.netstats.telegram_text(mesh.contacts(), now=now)
    check("🧩 Punti critici" in t and "Rip-Monte:" in t, "/rete: punti critici")
    st = core.netstats.all(30, mesh.contacts())
    check(st["topology"]["critical"] and st["health"], "pagina Statistiche: salute e punti critici")


def test_addressbook():
    db, mesh, core = setup()
    now = int(time.time())
    old = now - 60 * DAY
    keys = {"fav": "11" * 32, "vecchio": "22" * 32, "usato": "33" * 32, "rip": "44" * 32, "ignoto": "55" * 32,
            "futuro": "66" * 32}
    mesh.raw[keys["fav"]] = {**contact(keys["fav"], "Amico", 1, flags=1), "last_advert": old}
    mesh.raw[keys["vecchio"]] = {**contact(keys["vecchio"], "Vecchio", 1), "last_advert": old}
    mesh.raw[keys["usato"]] = {**contact(keys["usato"], "Tracker", 1), "last_advert": old}
    mesh.raw[keys["rip"]] = {**contact(keys["rip"], "Rip-Vecchio", 2), "last_advert": old}
    mesh.raw[keys["ignoto"]] = {**contact(keys["ignoto"], "Ignoto", 1), "last_advert": 0}
    mesh.raw[keys["futuro"]] = {**contact(keys["futuro"], "Orologio", 1), "last_advert": now + 400 * DAY}
    db.add_tracker(contact="Tracker", label="T")
    # sentito di recente dal gateway (storico dei nodi) anche se l'advert in rubrica è vecchio
    recent = "77" * 32
    mesh.raw[recent] = {**contact(recent, "Recente", 1), "last_advert": old}
    core.netstats.record_advert(recent, name="Recente", type="companion", adv_ts=5, now=now - DAY)
    ab = core.addressbook
    plan = ab.candidates(mesh.contacts(), now)
    names = [x["name"] for x in plan["remove"]]
    check(names == ["Vecchio"], f"da togliere solo Vecchio: {names}")
    check(plan["kept"]["favorite"] == 1 and plan["kept"]["used"] == 1 and plan["kept"]["relay"] >= 1
          and plan["kept"]["unknown"] == 2, "restano preferiti, usati, ripetitori e quelli senza data")
    ab.set_settings(relays=True)
    check("Rip-Vecchio" in [x["name"] for x in ab.candidates(mesh.contacts(), now)["remove"]],
          "con l'opzione anche i ripetitori vecchi")
    ab.set_settings(relays=False, days=90)
    check(not ab.candidates(mesh.contacts(), now)["remove"], "90 giorni: nessuno è così vecchio")
    ab.set_settings(days=30)
    notes = []

    async def collect(text, actions=None):
        notes.append(text)
    core.notifiers[:] = [collect]
    res = run(ab.run(now=now))
    check([x["name"] for x in res["removed"]] == ["Vecchio"] and keys["vecchio"] in mesh.removed
          and keys["fav"] not in mesh.removed, "pulizia: tolto Vecchio, il preferito resta")
    check(notes and "🧹" in notes[-1], "avviso su Telegram con i contatti tolti")
    # automatica: una volta al giorno dalle 4
    check(not ab.due(now), "spenta: non parte da sola")
    ab.set_settings(enabled=True)
    four = datetime.now().replace(hour=5, minute=0).timestamp()
    check(ab.due(four) and not ab.due(datetime.now().replace(hour=3).timestamp()), "accesa: parte dopo le 4")
    run(ab.tick(four))
    check(not ab.due(four + 60), "una volta sola al giorno")

    # pagina
    c = TestClient(create_app(core, Auth(db), {"mode": "lan"}))
    c.post("/api/setup", json={"username": "admin1", "password": "segreto1"})
    mesh.raw[keys["vecchio"]] = {**contact(keys["vecchio"], "Vecchio", 1), "last_advert": old}
    r = c.get("/api/contacts/cleanup").json()
    check(r["enabled"] and r["days"] == 30 and [x["name"] for x in r["preview"]["remove"]] == ["Vecchio"],
          "pagina: impostazioni e anteprima")
    r = c.put("/api/contacts/cleanup", json={"enabled": False, "days": 45, "relays": True}).json()
    check(not r["enabled"] and r["days"] == 45 and r["relays"], "pagina: impostazioni salvate")
    check(c.put("/api/contacts/cleanup", json={"days": 2}).status_code == 422, "meno di 7 giorni: rifiutato")
    r = c.post("/api/contacts/cleanup/run").json()
    check({x["name"] for x in r["removed"]} == {"Vecchio", "Rip-Vecchio"}, "pagina: Pulisci ora")
    check(c.get("/api/alerts/charts").json() == {"enabled": True}
          and c.put("/api/alerts/charts", json={"enabled": False}).json() == {"enabled": False}
          and db.get("tg_alert_charts") == "0", "pagina: grafico negli avvisi")
    r = c.get("/api/solar").json()
    check(r["enabled"] and isinstance(r["repeaters"], list), "pagina: previsione solare")
    check(c.put("/api/solar", json={"alerts": False}).json()["alerts"] is False, "pagina: avvisi solari spenti")
    mesh.connected = False
    check(c.post("/api/contacts/cleanup/run").status_code == 503, "radio scollegata: pulizia rifiutata")


def main():
    test_charts()
    test_graphs_data()
    test_bot_charts()
    test_solar()
    test_health()
    test_topology()
    test_addressbook()
    print("Tutti i test superati.")


if __name__ == "__main__":
    main()
