"""MeshWatch — bot Telegram, gestione: sistema, riepilogo giornaliero e settimanale, aggiornamento, firmware e backup."""
import asyncio
import time
from datetime import datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update

from .. import __version__, charts, maintenance, system
from ..core import maps_link, parse_hhmm
from ..firmware import parse_version
from .common import (BACKUP_BUTTONS, NOT_ADMIN, REPORT_WINDOW_MIN, _Chat, fmt_ts, fmt_uptime, log)


class ManageMixin:
    # ---------- sistema
    def system_text(self):
        i = system.info()
        lines = ["🖥 Sistema"]
        lines.append(" · ".join(x for x in (i.get("model"), i.get("hostname")) if x))
        row = []
        if i.get("temp_c") is not None:
            row.append(f"temperatura {i['temp_c']:.0f} °C" + (" 🔥" if i["temp_c"] >= 75 else ""))
        if i.get("load") is not None:
            row.append(f"carico {i['load']}")
        if i.get("uptime"):
            row.append(f"acceso da {fmt_uptime(i['uptime'])}")
        if row:
            lines.append(", ".join(row).capitalize())
        if i.get("mem_total_mb"):
            lines.append(f"Memoria libera {i['mem_free_mb']} su {i['mem_total_mb']} MB")
        lines.append(f"Disco libero {i['disk_free_gb']} su {i['disk_total_gb']} GB"
                     + (" ⚠️" if i["disk_free_gb"] < 1 else ""))
        if i.get("undervoltage_now"):
            lines.append("⚠️ Tensione bassa ADESSO: alimentatore o cavo insufficienti")
        elif i.get("undervoltage_since_boot"):
            lines.append("⚠️ Tensione bassa dall'ultimo avvio: controlla alimentatore e cavo")
        gw = self.core.gateway_node()
        lines.append(f"\n📻 Radio gateway {gw['name']}: {'collegata' if self.core.mesh.connected else 'NON collegata'}")
        try:
            d = maintenance.db_info(self.core.db)
            size = f"{d['db_size'] / 2**20:.1f} MB · " if d["db_size"] else ""
            since = f" dal {datetime.fromtimestamp(d['oldest']).strftime('%d/%m/%Y')}" if d["oldest"] else ""
            lines.append(f"💾 Database {size}{d['positions']} posizioni{since}")
            st = maintenance.settings(self.core.db)
            lines.append(f"Ultimo backup: {fmt_ts(st['last_backup'])}")
        except Exception as e:
            log.info("Informazioni sul database non disponibili: %s", e)
        if self.tiles is not None:
            ti = self.tiles.info()
            lines.append(f"🗺 Cache mappe: {ti['tiles']} tessere, {ti['size'] / 2**20:.0f} MB"
                         + ("" if ti["enabled"] else " (disattivata per la pagina)"))
        lines.append(f"MeshWatch {__version__}")
        return "\n".join(lines)

    async def system_cmd(self, update: Update, ctx):
        if self.ok(update):
            await update.effective_message.reply_text(self.system_text())

    # ---------- riepilogo giornaliero
    def report_time(self):
        return self.core.report_time()

    def report_text(self):
        now = int(time.time())
        lines = [f"☀️ Riepilogo MeshWatch – {datetime.now().strftime('%d/%m %H:%M')}"]
        if not self.core.mesh.connected:
            lines.append("⚠️ Radio gateway NON collegata")
        for t in self.core.trackers():
            st = self.core.tracker_stats(t["id"], now - 86400)
            last = self.core.db.last_position(t["id"])
            parts = [f"{st['km']:.1f} km" if st["points"] else "nessuna posizione"]
            if st["polls"]:
                parts.append(f"risposte {st['ok']}/{st['polls']} ({st['ok_pct']}%)")
            if st["batt_last"] is not None:
                parts.append(f"batteria {st['batt_last']:.2f} V")
            lines.append(f"\n📍 {t['label']}{' (in pausa)' if t['paused'] else ''}: " + ", ".join(parts))
            if last:
                lines.append(f"  ultima {fmt_ts(last['ts'])} {maps_link(last['lat'], last['lon'])}")
        reps = self.core.db.repeaters()
        if reps:
            lines.append("")
        for r in reps:
            last, good = self.core.db.repeater_latest(r["name"])
            if last and last["ok"] and good:
                lines.append(f"🟢 {r['name']}: {(good['bat_mv'] or 0) / 1000:.2f} V")
            elif last:
                lines.append(f"🔴 {r['name']}: non risponde, ultima risposta {fmt_ts(good['ts'] if good else None)}")
            else:
                lines.append(f"⚪ {r['name']}: nessun dato")
        try:
            net = self.core.netstats.summary(now)
            if net["nodes"]:
                bits = [f"{net['active_24h']} nodi attivi", f"{net['adverts_24h']} advert"]
                if net["packets_24h"]:
                    bits.append(f"{net['packets_24h']} pacchetti")
                if net["new_7d"]:
                    bits.append(f"{net['new_7d']} nuovi in 7 giorni")
                if net["gone"]:
                    bits.append(f"{net['gone']} spariti")
                lines.append("\n📶 Rete (24 ore): " + ", ".join(bits))
        except Exception as e:
            log.warning("Statistiche della rete nel riepilogo: %s", e)
        i = system.info()
        sysl = []
        if i.get("temp_c") is not None:
            sysl.append(f"{i['temp_c']:.0f} °C")
        sysl.append(f"disco libero {i['disk_free_gb']} GB")
        if i.get("undervoltage_now") or i.get("undervoltage_since_boot"):
            sysl.append("⚠️ tensione bassa")
        lines.append("\n🖥 Raspberry: " + ", ".join(sysl))
        return "\n".join(lines)

    async def send_report(self, chat):
        await chat.send_message(self.report_text(), disable_web_page_preview=True)
        since = int(time.time()) - 86400
        if charts.available() and any(self.core.db.positions_since(t["id"], since) for t in self.core.trackers()):
            try:
                await self.send_map(chat, None, 1)
            except Exception as e:
                log.warning("Mappa del riepilogo non inviata: %s", e)

    async def report_cmd(self, update: Update, ctx):
        if not self.ok(update):
            return
        arg = " ".join(ctx.args or []).strip().lower()
        if not arg:
            await self.send_report(update.effective_chat)
            when = self.report_time()
            await update.effective_message.reply_text(
                f"Riepilogo automatico: ogni giorno alle {when}." if when else
                "Riepilogo automatico spento. Si accende dalla pagina (Gestione → Telegram) "
                "oppure, da una chat admin, con /riepilogo 21:00")
            return
        if not self.is_admin(update):
            await update.effective_message.reply_text("Solo le chat admin possono cambiare il riepilogo automatico.")
            return
        if arg in ("no", "off", "basta", "stop"):
            self.core.set_report_time("")
            self.core.audit(f"telegram:{update.effective_chat.id}", "riepilogo automatico", "disattivato")
            await update.effective_message.reply_text("Riepilogo automatico disattivato.")
            return
        when = parse_hhmm(arg)
        if not when:
            await update.effective_message.reply_text("Uso: /riepilogo (adesso) · /riepilogo 21:00 (ogni giorno) · /riepilogo no")
            return
        self.core.set_report_time(when)
        self.core.audit(f"telegram:{update.effective_chat.id}", "riepilogo automatico", when)
        await update.effective_message.reply_text(f"Riepilogo automatico ogni giorno alle {when}, a tutte le chat autorizzate.")

    @staticmethod
    def report_slot(when, now=None):
        """Giorno del riepilogo da mandare adesso ("2026-11-22"), o None fuori dalla mezz'ora
        che segue l'orario. Se il servizio era fermo proprio a quell'ora, arriva appena riparte."""
        now = now or datetime.now()
        h, m = map(int, when.split(":"))
        sched = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if sched > now:
            sched -= timedelta(days=1)   # orario poco prima della mezzanotte, adesso è già il giorno dopo
        return sched.strftime("%Y-%m-%d") if now - sched < timedelta(minutes=REPORT_WINDOW_MIN) else None

    async def report_tick(self, now=None):
        sent = await self.weekly_tick(now)
        when = self.report_time()
        day = self.report_slot(when, now) if when else None
        if not day or self.core.db.get("tg_report_last") == day:
            return sent
        self.core.db.set("tg_report_last", day)
        await self.report_all()
        return True

    async def weekly_tick(self, now=None):
        """Riepilogo settimanale della rete nel giorno e all'ora scelti (entro mezz'ora, come quello giornaliero)."""
        w = self.core.weekly_settings()
        if not w["weekly"]:
            return False
        day = self.report_slot(w["weekly_time"], now)
        if not day or datetime.strptime(day, "%Y-%m-%d").weekday() != w["weekly_day"] \
                or self.core.db.get("tg_weekly_last") == day:
            return False
        self.core.db.set("tg_weekly_last", day)
        await self.report_all("week")
        return True

    async def report_all(self, kind="day"):
        """Riepilogo a tutte le chat autorizzate (ogni giorno o settimana, o dalla pagina con "Invia ora")."""
        send = self.send_weekly if kind == "week" else self.send_report
        for cid in self.allowed:
            try:
                await send(_Chat(self.app.bot, cid))
            except Exception as e:
                log.warning("Riepilogo non inviato a %s: %s", cid, e)

    # ---------- riepilogo settimanale della rete
    async def send_weekly(self, chat):
        contacts = self.core.mesh.contacts() if self.core.mesh.connected else []
        text = await asyncio.to_thread(self.core.netstats.weekly_text, contacts)
        await chat.send_message(text, disable_web_page_preview=True)
        if charts.available():
            try:
                await self.send_chart(chat, "n", "rete", 7)
            except Exception as e:
                log.warning("Grafico del riepilogo settimanale non inviato: %s", e)

    async def weekly_cmd(self, update: Update, ctx):
        if not self.ok(update):
            return
        await self.send_weekly(update.effective_chat)
        w = self.core.weekly_settings()
        days = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
        await update.effective_message.reply_text(
            f"Riepilogo settimanale automatico: ogni {days[w['weekly_day']]} alle {w['weekly_time']}." if w["weekly"]
            else "Riepilogo settimanale automatico spento: si accende dalla pagina (Gestione → Telegram).")

    async def report_loop(self):
        while True:
            await asyncio.sleep(30)
            try:
                await self.report_tick()
            except Exception as e:
                log.exception("Errore nel riepilogo giornaliero: %s", e)

    # ---------- aggiornamento del programma
    @staticmethod
    def _version_line(v):
        if not v or not v.get("sha"):
            return "versione installata dal kit SD (commit sconosciuto)"
        when = ""
        try:
            when = datetime.fromisoformat(v["date"].replace("Z", "+00:00")).astimezone().strftime("%d/%m/%Y %H:%M")
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
        return f"{v['sha'][:7]}" + (f" del {when}" if when else "") + (f" – {v['message']}" if v.get("message") else "")

    async def update_cmd(self, update: Update, ctx):
        """/aggiornamento: controlla GitHub e, se c'è una versione nuova, chiede conferma per installarla."""
        if not self.ok(update):
            return
        if not self.is_admin(update):
            await update.effective_message.reply_text("Solo le chat admin possono aggiornare MeshWatch.")
            return
        await self.update_check(update.effective_chat)

    async def update_check(self, chat):
        """Controlla GitHub e, se c'è una versione nuova, chiede conferma (anche dal pulsante
        "Installa" dell'avviso: su un avviso vecchio ricontrolla prima la versione)."""
        if self.updater is None:
            await chat.send_message("Aggiornamento non disponibile.")
            return
        from ..updater import UpdateError
        await chat.send_message("Controllo se c'è una nuova versione…")
        try:
            st = await self.updater.check()
        except UpdateError as e:
            await chat.send_message(f"❌ {e}")
            return
        lines = [f"⬆️ MeshWatch {__version__}", "Installata: " + self._version_line(st["installed"])]
        if st.get("rolled_back"):
            lines.append(f"⚠️ L'ultimo aggiornamento non partiva: rimessa la versione precedente ({st['rolled_back']}).")
        if st["job"]["state"] in ("download", "check", "deps", "install", "restarting"):
            lines.append(f"\nAggiornamento già in corso: {st['job']['message']}")
            await chat.send_message("\n".join(lines))
            return
        if not st["available"]:
            lines.append("\n✅ Hai già l'ultima versione.")
            await chat.send_message("\n".join(lines))
            return
        lines.append("Nuova: " + self._version_line(st["latest"]))
        if st["problems"]:
            lines.append("\nDa qui non si può aggiornare: " + "; ".join(st["problems"])
                         + ". Vedi il README, sezione Aggiornamenti.")
            await chat.send_message("\n".join(lines))
            return
        lines.append("\nDurante l'installazione (circa un minuto, di più se cambiano le librerie) pagina, radio "
                     "e bot si fermano. Se la nuova versione non parte torna da sola alla precedente.")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("⬆️ Aggiorna ora", callback_data="upd:go"),
                                    InlineKeyboardButton("✖ Annulla", callback_data="upd:no")]])
        await chat.send_message("\n".join(lines), reply_markup=kb)

    async def update_button(self, chat, q, what):
        if what != "go":
            await q.edit_message_text("Aggiornamento annullato.")
            return
        if self.updater is None:
            return
        from ..updater import UpdateError
        before = self.updater.job
        try:
            await self.updater.start()
        except UpdateError as e:
            await q.edit_message_text(f"❌ Aggiornamento non avviato: {e}")
            return
        self.core.audit(f"telegram:{chat.id}", "aggiornamento avviato")
        await q.edit_message_text("⬆️ Aggiornamento avviato: scarico e controllo la nuova versione, poi MeshWatch "
                                  "si riavvia. Circa 2 minuti dopo il riavvio arriva qui la conferma.")
        task = asyncio.create_task(self.update_progress(chat, before))
        self.core.tasks.add(task)
        task.add_done_callback(self.core.tasks.discard)

    async def update_progress(self, chat, before, every=2, limit=3600):
        """Segue l'aggiornamento avviato da Telegram: avvisa se aggiorna le librerie (lento) o se
        non riesce. Il riavvio non si annuncia qui (il bot si chiude subito): la conferma arriva
        dopo, da Updater.announce."""
        told_deps = False
        for _ in range(int(limit / every)):
            await asyncio.sleep(every)
            job = self.updater.job
            if job is before:
                continue
            if job["state"] == "deps" and not told_deps:
                told_deps = True
                await chat.send_message("📦 Aggiorno le librerie: può richiedere alcuni minuti.")
            elif job["state"] == "error":
                await chat.send_message(f"❌ Aggiornamento non riuscito: {job['message']}\nLa versione attuale resta com'era.")
                return
            elif job["state"] == "restarting":
                return

    # ---------- firmware MeshCore
    def firmware_text(self, st):
        lines = ["📦 Firmware MeshCore", f"Gateway: {st['model'] or 'modello sconosciuto'}"
                 f" · installato {st['installed'] or '?'}"]
        if st["board"]:
            lines.append(f"Scheda: {st['board']}" + ("" if self.core.firmware.saved_board() else " (riconosciuta in automatico)"))
        if st["latest"]:
            lines.append(f"Ultimo rilascio: {st['latest']['version']}"
                         + (" ✅ già installato" if not st["available"] and st["installed"] else ""))
        job = st["job"]
        if self.core.firmware.busy:
            lines.append(f"\n⏳ Aggiornamento in corso: {job['message']}")
        elif job["state"] in ("done", "error") and time.time() - job["ts"] < 3600:
            lines.append(("\n✅ " if job["state"] == "done" else "\n❌ ") + job["message"])
        if st["problems"]:
            lines.append("\nDa qui non si aggiorna: " + "; ".join(st["problems"]))
        elif st["tool_missing"]:
            lines.append("\nAl primo aggiornamento installo lo strumento per programmare la scheda (serve Internet).")
        if st["repeaters"]:
            lines.append("\nRipetitori" + (f" (ultimo {st['latest_repeater']})" if st.get("latest_repeater") else "") + ":")
            new = parse_version(st.get("latest_repeater"))
            for r in st["repeaters"]:
                v = parse_version(r["version"])
                mark = "⚪" if not v else ("🟢" if not new or v >= new else "🟠")
                lines.append(f"{mark} {r['name']}: {r['version'] or 'versione non ancora letta'}")
            if any(parse_version(r["version"]) and new and parse_version(r["version"]) < new for r in st["repeaters"]):
                lines.append("I ripetitori si aggiornano sul posto: /terminale → start ota, poi il WiFi del "
                             "ripetitore (ESP32) o l'app via Bluetooth (nRF52).")
        return "\n".join(lines)

    async def firmware_cmd(self, update: Update, ctx):
        if not self.ok(update):
            return
        if not self.is_admin(update):
            await update.effective_message.reply_text(NOT_ADMIN)
            return
        await update.effective_message.reply_text("Controllo le versioni del firmware…")
        await self.firmware_reply(update.effective_chat)

    # ---------- backup
    def backup_text(self):
        st = maintenance.settings(self.core.db)
        d = maintenance.db_info(self.core.db)
        size = f"{d['db_size'] / 2**20:.1f} MB" if d["db_size"] else "?"
        week = (f"ogni settimana, {maintenance.KIND_LABEL[st['backup_kind']]}" if st["backup_telegram"] else "spento")
        return ("💾 Backup di MeshWatch\n"
                "⚙️ Configurazione: dispositivi, ripetitori, utenti, avvisi e config.yaml (pochi kB, senza storico)\n"
                f"🗄️ Dati: il database completo con tutto lo storico ({size})\n"
                "📦 Completo: dati e config.yaml insieme\n\n"
                f"Backup automatico: {week}\n"
                f"Ultimo automatico: {fmt_ts(st['last_backup'])}\n"
                + ("🔒 Protetti da password: si aprono con 7-Zip." if st["backup_protected"]
                   else "🔓 Senza password (si imposta dalla pagina, Gestione → Sistema → Backup).")
                + "\n\nScegli quale backup ricevere adesso in questa chat:")

    def backup_keyboard(self):
        st = maintenance.settings(self.core.db)
        cur = st["backup_kind"] if st["backup_telegram"] else "off"
        mark = lambda k, t: ("✅ " if k == cur else "") + t   # noqa: E731
        return InlineKeyboardMarkup([
            [InlineKeyboardButton(t, callback_data="bk:send:" + k) for k, t in BACKUP_BUTTONS],
            [InlineKeyboardButton("Automatico ogni settimana:", callback_data="bk:info")],
            [InlineKeyboardButton(mark(k, t.split(" ", 1)[1]), callback_data="bk:week:" + k) for k, t in BACKUP_BUTTONS]
            + [InlineKeyboardButton(mark("off", "Spento"), callback_data="bk:week:off")]])

    async def backup_cmd(self, update: Update, ctx):
        if not self.ok(update):
            return
        if not self.is_admin(update):
            await update.effective_message.reply_text(NOT_ADMIN)
            return
        arg = " ".join(ctx.args or []).strip().lower()
        kind = next((k for k in maintenance.KINDS if arg and k.startswith(arg)), None)
        if kind:
            await self.send_backup_here(update.effective_chat, kind)
            return
        await update.effective_message.reply_text(self.backup_text(), reply_markup=self.backup_keyboard())

    async def backup_button(self, chat, q, rest):
        what, _, kind = rest.partition(":")
        if what == "send" and kind in maintenance.KINDS:
            await self.send_backup_here(chat, kind)
        elif what == "week" and (kind in maintenance.KINDS or kind == "off"):
            db = self.core.db
            db.set("backup_telegram", "0" if kind == "off" else "1")
            if kind != "off":
                db.set("backup_kind", kind)
            self.core.audit(f"telegram:{chat.id}", "backup su Telegram",
                            "spento" if kind == "off" else f"ogni settimana, {kind}")
            try:
                await q.edit_message_text(self.backup_text(), reply_markup=self.backup_keyboard())
            except Exception as e:   # testo uguale a prima: Telegram rifiuta la modifica
                log.debug("Messaggio del backup non modificato: %s", e)
        elif what == "info":
            await chat.send_message("Scegli nella riga sotto quale backup ricevere ogni settimana nelle chat admin, "
                                    "oppure Spento.")

    async def send_backup_here(self, chat, kind):
        """Backup richiesto da una chat admin: arriva solo a quella chat."""
        from telegram import InputFile
        await chat.send_message(f"Preparo il backup ({maintenance.KIND_LABEL[kind]})…")
        try:
            data, name = await asyncio.to_thread(maintenance.make_backup, self.core.db,
                                                 self.core.cfg.get("_config_path"), kind)
        except maintenance.BackupError as e:
            await chat.send_message(f"❌ {e}")
            return
        if len(data) > self.max_file:
            await chat.send_message(f"❌ Il backup pesa {len(data) / 2**20:.0f} MB: Telegram accetta file fino a 50 MB. "
                                    "Scaricalo dalla pagina (Gestione → Sistema → Backup) oppure riduci i giorni di "
                                    "dati conservati. Il backup della configurazione si può sempre mandare qui.")
            return
        protected = maintenance.settings(self.core.db)["backup_protected"]
        caption = (f"💾 Backup di MeshWatch: {maintenance.KIND_LABEL[kind]}"
                   + (" 🔒 protetto da password: si apre con 7-Zip." if protected
                      else ". Contiene password: conservalo con cura.")
                   + "\nSi ripristina dalla pagina: Gestione → Sistema → Ripristina un backup.")
        await self.app.bot.send_document(chat.id, InputFile(data, filename=name), caption=caption,
                                         read_timeout=60, write_timeout=60)
        self.core.audit(f"telegram:{chat.id}", "backup inviato su Telegram", name)

    async def firmware_reply(self, chat, force=True):
        from ..firmware import FirmwareError
        try:
            st = await self.core.firmware.status(force=force)
        except FirmwareError as e:
            await chat.send_message(f"❌ {e}")
            return
        kb = []
        if not st["problems"] and not self.core.firmware.busy:
            label = (f"⬆️ Aggiorna a {st['latest']['version']}" if st["available"]
                     else f"🔁 Reinstalla {st['latest']['version']}")
            kb.append([InlineKeyboardButton(label, callback_data="fw:go")])
        if not self.core.firmware.busy:
            choices = [b for b in st["suggested"] if b != st["board"]]
            kb += [[InlineKeyboardButton(f"Scheda: {b}", callback_data="fw:b:" + b[:56])] for b in choices[:4]]
        await chat.send_message(self.firmware_text(st), reply_markup=InlineKeyboardMarkup(kb) if kb else None)

    async def firmware_button(self, chat, q, what):
        from ..firmware import FirmwareError
        if what.startswith("b:"):
            self.core.firmware.set_board(what[2:])
            self.core.audit(f"telegram:{chat.id}", "scheda del gateway", what[2:])
            await q.edit_message_reply_markup(None)
            await self.firmware_reply(chat, force=False)
            return
        if what == "go":
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Sì, aggiorna", callback_data="fw:yes"),
                                        InlineKeyboardButton("✖ Annulla", callback_data="fw:no")]])
            await q.edit_message_reply_markup(None)
            await chat.send_message("Aggiorno il firmware del gateway? Per qualche minuto niente radio: posizioni, "
                                    "ripetitori e chat si fermano. Non scollegare la radio durante la scrittura.",
                                    reply_markup=kb)
            return
        if what == "no":
            await q.edit_message_text("Aggiornamento del firmware annullato.")
            return
        if what == "yes":
            try:
                st = await self.core.firmware.start(f"telegram:{chat.id}", notify=chat.send_message)
            except FirmwareError as e:
                await q.edit_message_text(f"❌ Aggiornamento non avviato: {e}")
                return
            await q.edit_message_text(f"⬆️ Aggiornamento del gateway a {st['latest']['version']} ({st['board']}) "
                                      "avviato. Ti scrivo qui a ogni passaggio.")
