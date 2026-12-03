"""MeshWatch — bot Telegram, dispositivi: posizione, traccia, statistiche, sensori, percorso, diretta e mappa."""
import json
import time
from datetime import datetime

from telegram.error import BadRequest, NetworkError, TimedOut
from telegram import Update

from .. import charts
from ..core import maps_link
from .common import (FOLLOW_MAX_H, NO_PIL, fmt_ts, follow_buttons, log, period_buttons, period_text,
                     position_buttons, thin)


class DevicesMixin:
    # ---------- statistiche, sensori, percorso
    def stats_text(self, t, days=1):
        days = max(1, min(days, 365))
        st = self.core.tracker_stats(t["id"], int(time.time()) - days * 86400)
        period = "ultime 24 ore" if days == 1 else f"ultimi {days} giorni"
        lines = [f"📊 {t['label']} – {period}"]
        if st["points"]:
            lines.append(f"Percorsi {st['km']:.1f} km · in movimento circa {st['moving_h']:.1f} h · {st['points']} posizioni")
        else:
            lines.append("Nessuna posizione nel periodo.")
        if st["polls"]:
            lines.append(f"Risposte {st['ok']} su {st['polls']} richieste ({st['ok_pct']}%)")
        if st["alt_max"] is not None:
            lines.append(f"Quota da {st['alt_min']:.0f} a {st['alt_max']:.0f} m")
        if st["batt_last"] is not None:
            lines.append(f"Batteria {st['batt_first']:.2f} → {st['batt_last']:.2f} V")
        return "\n".join(lines)

    def sensors_text(self, t):
        from ..core import fmt_sensor
        sensors, _ = self.core.sensors_state(t["id"], int(time.time()))
        if not sensors:
            return f"{t['label']} non ha ancora mandato valori dei sensori."
        lines = [f"🌡️ Sensori di {t['label']}"]
        for x in sensors:
            lines.append(f"{x['label']}: {fmt_sensor(x['type'], x['channel'], x['value'])} ({fmt_ts(x['ts'])})")
        return "\n".join(lines)

    def route_desc(self, t, hops, path):
        """Percorso in parole: diretto, in flood o gateway → ripetitori → nodo."""
        if hops is None or hops < 0:
            return "percorso sconosciuto: la richiesta è stata diffusa in flood"
        nodes = self.core.resolve_path(path)
        if hops == 0 or not nodes:
            return "diretto: il gateway lo sente senza ripetitori"
        names = [(n["name"] or n["hash"]) + ("?" if n["ambiguous"] else "") for n in nodes]
        gw = self.core.gateway_node()["name"]
        return f"{hops} salt{'o' if hops == 1 else 'i'}: {gw} → " + " → ".join(names) + f" → {t['label']}"

    def route_text(self, t):
        r = self.core.route(t["id"])
        if not r:
            return f"Nessun percorso registrato per {t['label']}."
        return f"🛰 Percorso di {t['label']} ({fmt_ts(r['ts'])})\n{self.route_desc(t, r['hops'], [n['hash'] for n in r['nodes']])}"

    @staticmethod
    def _days_args(ctx, default):
        """/comando [giorni] [nome] → (giorni, nome)."""
        args = list(ctx.args or [])
        days = int(args.pop(0)) if args and args[0].isdigit() else default
        return max(1, min(days, 365)), " ".join(args)

    def _with_days(self, action, default):
        async def handler(update, ctx):
            days, name = self._days_args(ctx, default)
            await self.pick(update, action, str(days), name)
        return handler

    async def stats(self, update: Update, ctx):
        days, name = self._days_args(ctx, 1)
        await self.pick(update, "stats", str(days), name)

    # ---------- posizione in diretta (live location di Telegram)
    async def follow(self, update: Update, ctx):
        args = list(ctx.args or [])
        hours = int(args.pop(0)) if args and args[0].isdigit() else 2
        await self.pick(update, "follow", str(max(1, min(hours, FOLLOW_MAX_H))), " ".join(args))

    def _load_live(self):
        try:
            items = json.loads(self.core.db.get("tg_live") or "[]")
            now = time.time()
            return {(int(c), int(t)): (int(m), float(u)) for c, t, m, u in items if float(u) > now}
        except (ValueError, TypeError) as e:
            log.info("Posizioni in diretta salvate non leggibili: %s", e)
            return {}

    def _save_live(self):
        self.core.db.set("tg_live", json.dumps([[c, t, m, u] for (c, t), (m, u) in self.live.items()]))

    async def follow_start(self, chat, t, hours):
        p = self.core.db.last_position(t["id"])
        if not p:
            await chat.send_message(f"Nessuna posizione di {t['label']} da condividere.")
            return
        old = self.live.pop((chat.id, t["id"]), None)
        if old:
            await self._stop_live(chat.id, old[0])
        msg = await chat.send_location(latitude=p["lat"], longitude=p["lon"], live_period=hours * 3600)
        self.live[(chat.id, t["id"])] = (msg.message_id, time.time() + hours * 3600)
        self._save_live()
        self.core.audit(f"telegram:{chat.id}", "posizione in diretta", f"{t['label']}: {hours} h")
        await chat.send_message(
            f"📡 Posizione in diretta di {t['label']} per {hours} or{'a' if hours == 1 else 'e'}: si sposta a ogni nuova "
            f"posizione (ogni {self.core.interval_min(t)} min). /basta per smettere.",
            reply_markup=follow_buttons(t, hours))

    async def on_position(self, t, p):
        changed = False
        for (chat_id, tid), (msg_id, until) in list(self.live.items()):
            if tid != t["id"]:
                continue
            if time.time() > until:
                self.live.pop((chat_id, tid), None)
                changed = True
                continue
            try:
                await self.app.bot.edit_message_live_location(
                    chat_id=chat_id, message_id=msg_id, latitude=p["lat"], longitude=p["lon"])
            except (NetworkError, TimedOut) as e:
                if isinstance(e, BadRequest) and "not modified" not in str(e).lower():
                    log.info("Posizione in diretta terminata (%s): %s", t["label"], e)
                    self.live.pop((chat_id, tid), None)
                    changed = True
                elif not isinstance(e, BadRequest):   # rete giù: si riprova alla prossima posizione
                    log.info("Posizione in diretta non aggiornata (%s): %s", t["label"], e)
            except Exception as e:   # fermata dall'utente, chat che ha bloccato il bot…
                log.info("Posizione in diretta terminata (%s): %s", t["label"], e)
                self.live.pop((chat_id, tid), None)
                changed = True
        if changed:
            self._save_live()

    async def _stop_live(self, chat_id, msg_id):
        try:
            await self.app.bot.stop_message_live_location(chat_id=chat_id, message_id=msg_id)
        except Exception:
            pass   # già scaduta o fermata da Telegram

    async def stop_one(self, chat, tid):
        """Pulsante ⏹ Basta: ferma la posizione in diretta di quel dispositivo in questa chat."""
        item = self.live.pop((chat.id, tid), None)
        if item:
            await self._stop_live(chat.id, item[0])
            self._save_live()
        await chat.send_message("Posizione in diretta fermata." if item else "Posizione in diretta già terminata.")

    async def unfollow(self, update: Update, ctx):
        if not self.ok(update):
            return
        chat = update.effective_chat.id
        mine = [k for k in self.live if k[0] == chat]
        for k in mine:
            await self._stop_live(chat, self.live.pop(k)[0])
        if mine:
            self._save_live()
        await update.effective_message.reply_text("Posizione in diretta fermata." if mine else "Nessuna posizione in diretta attiva.")

    # ---------- mappa (immagine)
    async def _photo(self, chat, data, caption, reply_markup=None):
        await chat.send_photo(photo=data, caption=caption[:1024], read_timeout=60, write_timeout=60,
                              reply_markup=reply_markup)

    async def _busy(self, chat):
        try:   # "sta inviando una foto…": disegnare sul Raspberry richiede qualche secondo
            await chat.send_action("upload_photo")
        except Exception:
            pass

    async def _get_tile(self, z, x, y):
        if self.tiles is None:
            from ..tiles import TileCache
            self.tiles = TileCache(self.core.db)
        data, _, _ = await self.tiles.get("osm", z, x, y, force=True)
        return data

    def _color(self, t):
        ids = [x["id"] for x in self.core.trackers()]
        i = ids.index(t["id"]) if t["id"] in ids else 0
        return t.get("color") or charts.PALETTE[i % len(charts.PALETTE)]

    def _net_markers(self, fit=False):
        """Gateway e ripetitori con posizione. Non allargano la mappa (fit=False): compaiono
        solo se stanno nella zona della traccia."""
        out = []
        try:
            gw = self.core.gateway_node()
            if gw.get("lat") is not None:
                out.append({"lat": gw["lat"], "lon": gw["lon"], "color": "#3ccf8e", "shape": "square",
                            "size": 7, "label": gw["name"], "fit": fit})
            for c in self.core.mesh.contacts():
                if c.get("type") == "ripetitore" and (c.get("lat") or c.get("lon")):
                    out.append({"lat": c["lat"], "lon": c["lon"], "color": "#f2c94c", "shape": "diamond",
                                "size": 7, "label": c["name"], "fit": fit})
        except Exception as e:
            log.info("Nodi della rete non disponibili per la mappa: %s", e)
        return out

    async def send_map(self, chat, t, days=1):
        """Mappa con la traccia del periodo e l'ultima posizione; t=None: tutti i dispositivi."""
        ts = [t] if t else self.core.trackers()
        if not charts.available():
            for x in ts:
                await self.track(chat, x)
            await chat.send_message(NO_PIL)
            return
        await self._busy(chat)
        since = int(time.time()) - days * 86400
        tracks, markers, lines = [], [], []
        for x in ts:
            pts = self.core.db.positions_since(x["id"], since)
            last = self.core.db.last_position(x["id"])
            color = self._color(x)
            if pts:
                tracks.append({"color": color, "points": thin([(p["lat"], p["lon"]) for p in pts], 1500)})
            if last:
                when = datetime.fromtimestamp(last["ts"])
                fmt = "%H:%M" if when.date() == datetime.now().date() else "%d/%m %H:%M"
                markers.append({"lat": last["lat"], "lon": last["lon"], "color": color, "size": 9, "bold": True,
                                "label": f"{x['label']} {when.strftime(fmt)}"})
                st = self.core.tracker_stats(x["id"], since)
                lines.append(f"{x['label']}: " + (f"{st['km']:.1f} km, {st['points']} posizioni" if pts
                                                  else "nessuna posizione nel periodo")
                             + f"\n  ultima {fmt_ts(last['ts'])} {maps_link(last['lat'], last['lon'])}")
        if not markers:
            await chat.send_message("Nessuna posizione registrata" + (f" per {t['label']}." if t else "."))
            return
        title = f"🗺 {t['label'] if t else 'Tutti i dispositivi'} – {period_text(days)}"
        kb = period_buttons("map", t["id"] if t else "all", days)
        try:
            img = await charts.static_map(self._get_tile, tracks, markers + self._net_markers())
        except Exception as e:   # un errore nel disegno non deve lasciare la chat senza risposta
            log.exception("Mappa non disegnata: %s", e)
            img = None
        if not img:
            await chat.send_message(title + "\n" + "\n".join(lines) + "\n(immagine della mappa non disponibile)",
                                    disable_web_page_preview=True, reply_markup=kb)
            return
        await self._photo(chat, img, title + "\n" + "\n".join(lines), reply_markup=kb)

    async def _send_pos(self, chat, p, title, route=None, t=None):
        await chat.send_location(latitude=p["lat"], longitude=p["lon"])
        txt = f"{title}\n{fmt_ts(p['ts'])}" + (" (dall'advert)" if p.get("src") == "advert" else "")
        txt += f"\n{maps_link(p['lat'], p['lon'])}"
        if p.get("alt") is not None:
            txt += f"\nQuota {p['alt']:.0f} m"
        if p.get("batt_v") is not None:
            txt += f" · batteria {p['batt_v']:.2f} V"
        if route:
            txt += f"\n🛰 {route}"
        await chat.send_message(txt, disable_web_page_preview=True, reply_markup=position_buttons(t) if t else None)

    async def position_now(self, chat, t):
        await chat.send_message(f"Chiedo la posizione a {t['label']}… (può volerci un paio di minuti)")
        start = int(time.time())
        res = await self.core.poll_tracker(t["id"])
        if res and res["lat"] is not None:
            res["ts"] = int(time.time())
            await self._send_pos(chat, res, f"📍 {t['label']} adesso", route=self.route_desc(t, res.get("hops"), res.get("path")), t=t)
            return
        if res:
            await chat.send_message(f"{t['label']} ha risposto ma il GPS non ha ancora il fix."
                                    + (f" Batteria {res['batt_v']:.2f} V." if res.get("batt_v") else "")
                                    + f"\n🛰 {self.route_desc(t, res.get('hops'), res.get('path'))}")
        else:
            txt = f"❌ {t['label']} non ha risposto."
            p = self.core.db.last_poll(t["id"])
            if p and not p["ok"] and p["ts"] >= start:
                if p["hops"] is None or p["hops"] < 0:
                    txt += "\nTentativi: tre volte in flood."
                else:
                    txt += ("\nTentativi: prima sul percorso salvato ("
                            + self.route_desc(t, p["hops"], p["path"]) + "), poi due volte in flood.")
            await chat.send_message(txt)
        await self.last_position(chat, t)

    async def last_position(self, chat, t):
        p = self.core.db.last_position(t["id"])
        if not p:
            await chat.send_message(f"Nessuna posizione registrata per {t['label']}.")
            return
        await self._send_pos(chat, p, f"🕓 Ultima posizione di {t['label']}", t=t)

    async def track(self, chat, t):
        pts = self.core.db.positions_since(t["id"], int(time.time()) - 12 * 3600)
        if not pts:
            await chat.send_message(f"Nessuna posizione di {t['label']} nelle ultime 12 ore.")
            return
        lines = [f"🧭 {t['label']} – ultime 12 ore ({len(pts)} punti)"]
        for p in pts[-15:]:
            lines.append(f"{datetime.fromtimestamp(p['ts']).strftime('%H:%M')}  {maps_link(p['lat'], p['lon'])}")
        await chat.send_message("\n".join(lines), disable_web_page_preview=True)

    async def interval(self, update: Update, ctx):
        if not self.ok(update):
            return
        try:
            m = int(ctx.args[0])
        except (IndexError, ValueError):
            await update.effective_message.reply_text("Uso: /intervallo 30 (oppure /intervallo 30 nome)")
            return
        await self.pick(update, "interval", str(m), " ".join(ctx.args[1:]))
