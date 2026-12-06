"""MeshWatch — bot Telegram.

Il bot è diviso per area: common (costanti e pulsanti), devices, network e manage
(mixin con i comandi di ciascuna area); qui la classe Bot con avvio, permessi, scelta del
dispositivo e pulsanti."""
import asyncio
import time

import httpx
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TimedOut
from telegram.request import HTTPXRequest
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          filters)

from .. import charts, graphs
from .common import (ADMIN_ACTIONS, BTN_LAST, BTN_TRACK, BTN_NODES, BTN_FOLLOW, BTN_STATS, BTN_SYSTEM,
                     BTN_NET, BACKUP_BUTTONS, BTN_CHART, BTN_MAP, BTN_POS, BTN_REPORT, BUTTON_ACTIONS,
                     COMMANDS, FAV_PAGE, FOLLOW_HOURS, FOLLOW_MAX_H, KEYBOARD, KEYBOARD_NEWS,
                     KEYBOARD_VERSION, NODES_BUTTONS, NOT_ADMIN, NO_PIL, PERIODS, REPORT_WINDOW_MIN,
                     TG_MAX_FILE, _btn, _rows, alert_buttons, fmt_ts, fmt_uptime, follow_buttons, log,
                     period_buttons, period_text, position_buttons, thin, traffic_text)
from .devices import DevicesMixin
from .manage import ManageMixin
from .network import NetworkMixin

__all__ = ["Bot", "BTN_LAST", "BTN_TRACK", "BTN_NODES", "BTN_FOLLOW", "BTN_STATS", "BTN_SYSTEM", "BTN_NET",
           "ADMIN_ACTIONS", "BACKUP_BUTTONS", "BTN_CHART", "BTN_MAP", "BTN_POS", "BTN_REPORT",
           "BUTTON_ACTIONS", "COMMANDS", "FAV_PAGE", "FOLLOW_HOURS", "FOLLOW_MAX_H", "KEYBOARD",
           "KEYBOARD_NEWS", "KEYBOARD_VERSION", "NODES_BUTTONS", "NOT_ADMIN", "NO_PIL", "PERIODS",
           "REPORT_WINDOW_MIN", "TG_MAX_FILE", "alert_buttons", "fmt_ts", "fmt_uptime", "follow_buttons",
           "period_buttons", "period_text", "position_buttons", "thin", "traffic_text"]


class Bot(DevicesMixin, NetworkMixin, ManageMixin):
    def __init__(self, cfg, core, tiles=None, updater=None):
        self.core = core
        self.max_file = TG_MAX_FILE   # limite di Telegram per i file (i test lo abbassano)
        self.updater = updater   # aggiornamento del programma (lo stesso della pagina)
        self.tiles = tiles   # cache delle mappe condivisa con la pagina (vedi __main__)
        self.report_task = self.keyboard_task = None
        self.allowed = set(int(x) for x in cfg.get("allowed_chat_ids") or [])
        # chi può gestire (terminale, pausa, intervallo, ...); se vuoto, tutte le chat autorizzate.
        # Una chat admin è anche autorizzata, anche se manca in allowed_chat_ids.
        self.admins = set(int(x) for x in cfg.get("admin_chat_ids") or []) or set(self.allowed)
        self.allowed |= self.admins
        # nei gruppi la chat è di tutti i membri: per le azioni da admin conta chi scrive,
        # che deve stare qui oppure avere la sua chat privata tra le chat admin
        self.admin_users = set(int(x) for x in cfg.get("admin_user_ids") or [])
        self.sessions = {}   # chat_id -> (nome ripetitore, scadenza)
        self.pending = {}    # token -> (chat_id, nodo, comando)
        self.fav_query = {}  # chat_id -> ricerca di /preferiti, per i pulsanti
        # (chat_id, tracker_id) -> (id del messaggio con la posizione in diretta, scadenza);
        # salvate nel database: dopo un riavvio il pin continua a spostarsi
        self.live = self._load_live()
        # concurrent_updates: un comando che aspetta la radio non blocca gli altri
        self.app = (Application.builder().token(cfg["token"]).concurrent_updates(True)
                    .request(self._request()).get_updates_request(self._request(read_timeout=30))
                    .build())
        a = self.app
        a.add_handler(CommandHandler("start", self.start))
        a.add_handler(CommandHandler(["aiuto", "help"], self.help))
        # i comandi sui dispositivi accettano il nome: /posizione escursionista
        for cmd, action in (("posizione", "pos"), ("ultima", "last"), ("dove", "last"), ("traccia", "track"),
                            ("pausa", "pause"), ("riprendi", "resume"), ("sensori", "sens"), ("percorso", "route")):
            a.add_handler(CommandHandler(cmd, self._by_name(action)))
        a.add_handler(CommandHandler("stats", self.stats))
        a.add_handler(CommandHandler("mappa", self._with_days("map", 1)))
        a.add_handler(CommandHandler("sistema", self.system_cmd))
        a.add_handler(CommandHandler("riepilogo", self.report_cmd))
        a.add_handler(CommandHandler("settimana", self.weekly_cmd))

        a.add_handler(CommandHandler("segui", self.follow))
        a.add_handler(CommandHandler("basta", self.unfollow))
        a.add_handler(CommandHandler("intervallo", self.interval))
        a.add_handler(CommandHandler("nodi", self.nodes))
        a.add_handler(CommandHandler("rete", self.network_cmd))
        a.add_handler(CommandHandler(["grafico", "grafici"], self.chart_cmd))
        a.add_handler(CommandHandler("aggiorna", self.refresh_nodes))
        a.add_handler(CommandHandler("advert", self.advert))
        a.add_handler(CommandHandler(["preferiti", "preferito"], self.favorites_cmd))
        a.add_handler(CommandHandler(["aggiornamento", "versione"], self.update_cmd))
        a.add_handler(CommandHandler("firmware", self.firmware_cmd))
        a.add_handler(CommandHandler("backup", self.backup_cmd))
        a.add_handler(CommandHandler("terminale", self.term_start))
        a.add_handler(CommandHandler("fine", self.term_end))
        a.add_handler(MessageHandler(filters.Text([BTN_POS]), lambda u, c: self.pick(u, "pos")))
        a.add_handler(MessageHandler(filters.Text([BTN_LAST]), lambda u, c: self.pick(u, "last")))
        a.add_handler(MessageHandler(filters.Text([BTN_TRACK]), lambda u, c: self.pick(u, "track")))
        a.add_handler(MessageHandler(filters.Text([BTN_NODES]), self.nodes))
        a.add_handler(MessageHandler(filters.Text([BTN_NET]), self.network_cmd))
        a.add_handler(MessageHandler(filters.Text([BTN_CHART]), self.chart_cmd))
        a.add_handler(MessageHandler(filters.Text([BTN_MAP]), lambda u, c: self.pick(u, "map", "1")))
        a.add_handler(MessageHandler(filters.Text([BTN_FOLLOW]), lambda u, c: self.pick(u, "follow", "2")))
        a.add_handler(MessageHandler(filters.Text([BTN_STATS]), lambda u, c: self.pick(u, "stats", "1")))
        a.add_handler(MessageHandler(filters.Text([BTN_REPORT]), self.report_cmd))
        a.add_handler(MessageHandler(filters.Text([BTN_SYSTEM]), self.system_cmd))
        a.add_handler(CallbackQueryHandler(self.on_button))
        a.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.term_text))
        a.add_error_handler(self.on_error)
        core.notifiers.append(self.broadcast)
        core.file_senders.append(self.send_file)
        core.position_listeners.append(self.on_position)
        core.reporters.append(self.report_all)

    @staticmethod
    def _request(read_timeout=10):
        """Connessione a Telegram solo via IPv4 (sul Raspberry IPv6 non funziona e faceva
        fallire alcune richieste) e con qualche nuovo tentativo automatico."""
        return HTTPXRequest(
            connect_timeout=10, read_timeout=read_timeout, write_timeout=10, pool_timeout=5,
            httpx_kwargs={"transport": httpx.AsyncHTTPTransport(local_address="0.0.0.0", retries=3)})

    async def on_error(self, update, ctx):
        e = ctx.error
        if isinstance(e, (NetworkError, TimedOut)):
            log.warning("Telegram non raggiungibile: %s", e)   # una riga, niente traceback
        else:
            log.error("Errore nel bot: %r", e, exc_info=e)

    async def start_forever(self, first_wait=10, max_wait=300):
        """Collegamento a Telegram con nuovi tentativi: senza Internet all'avvio (rete o DNS
        non ancora pronti) il programma non deve fermarsi, né la pagina restare spenta."""
        wait = first_wait
        while True:
            try:
                await self.run()
                return
            except (NetworkError, TimedOut) as e:
                log.warning("Telegram non raggiungibile all'avvio (%s): riprovo tra %d s", e, wait)
            except Exception as e:   # es. token sbagliato: il bot resta spento, il resto funziona
                log.error("Bot Telegram non avviato: %r", e)
                if "Unauthorized" in type(e).__name__ or "InvalidToken" in type(e).__name__:
                    return
            await asyncio.sleep(wait)
            wait = min(max_wait, wait * 2)

    async def run(self):
        await self.app.initialize()
        await self.app.start()
        # i comandi arrivati mentre il servizio era fermo vengono eseguiti,
        # tranne quelli più vecchi di 3 minuti (vedi self.ok)
        await self.app.updater.start_polling(drop_pending_updates=False)
        log.info("Bot Telegram attivo")
        self.report_task = asyncio.create_task(self.report_loop())
        # in sottofondo: senza Internet non deve ritardare l'avvio della pagina
        self.keyboard_task = asyncio.create_task(self.send_new_keyboard())
        try:   # menu dei comandi che Telegram mostra scrivendo "/"
            from telegram import BotCommand
            await self.app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
        except Exception as e:
            log.info("Menu dei comandi non impostato: %s", e)

    async def send_new_keyboard(self):
        """Telegram tiene la tastiera finché il bot non ne manda un'altra: dopo un aggiornamento
        che la cambia la rimanda una volta a ogni chat, con i pulsanti nuovi."""
        if self.core.db.get("tg_keyboard") == KEYBOARD_VERSION:
            return
        done = set((self.core.db.get("tg_keyboard_chats") or "").split(","))   # già mandata (giro precedente)
        for chat in self.allowed:
            if str(chat) in done:
                continue
            try:
                await self.app.bot.send_message(chat, KEYBOARD_NEWS, reply_markup=KEYBOARD)
            except (NetworkError, TimedOut) as e:
                log.info("Tastiera non inviata (Telegram non raggiungibile): %s", e)
                return   # riprova al prossimo avvio, solo alle chat che non l'hanno ricevuta
            except Exception as e:
                log.info("Tastiera non inviata a %s: %s", chat, e)   # chat che ha bloccato il bot, ID sbagliato…
            done.add(str(chat))
            self.core.db.set("tg_keyboard_chats", ",".join(sorted(x for x in done if x)))
        self.core.db.set("tg_keyboard", KEYBOARD_VERSION)
        self.core.db.set("tg_keyboard_chats", "")

    @staticmethod
    async def _deliver(chat, what, send, attempts, wait):
        """Una consegna a una chat: se la rete cade riprova per qualche minuto, se Telegram chiede
        di rallentare aspetta quanto dice; una chat che ha bloccato il bot (o un ID sbagliato)
        si salta. Mai un'eccezione: le altre chat ricevono comunque."""
        for attempt in range(attempts):
            try:
                await send()
                return True
            except RetryAfter as e:
                ra = e.retry_after
                delay = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
                log.warning("%s per %s: Telegram chiede di aspettare %.0f s", what, chat, delay)
                await asyncio.sleep(delay + 1)
            except (NetworkError, TimedOut) as e:
                if isinstance(e, BadRequest):   # BadRequest deriva da NetworkError ma non si risolve riprovando
                    log.warning("%s non inviato a %s: %s", what, chat, e)
                    return False
                log.warning("%s non inviato a %s (tentativo %d): %s", what, chat, attempt + 1, e)
                await asyncio.sleep(wait(attempt))
            except Forbidden as e:
                log.warning("%s non inviato a %s: la chat ha bloccato il bot (%s)", what, chat, e)
                return False
            except Exception as e:
                log.warning("%s non inviato a %s: %r", what, chat, e)
                return False
        return False

    def alert_charts_on(self):
        return self.core.db.get("tg_alert_charts", "1") == "1"

    async def _alert_png(self, actions):
        """Grafico delle ultime 48 ore per l'avviso, se ne chiede uno (azione "chart")."""
        spec = next((a[1:] for a in actions or [] if a and a[0] == "chart"), None)
        if not spec or not charts.available() or not self.alert_charts_on():
            return None
        try:
            contacts = self.core.mesh.contacts() if self.core.mesh.connected else []
            return await asyncio.to_thread(graphs.alert_chart, self.core, spec, None, contacts)
        except Exception as e:   # senza grafico l'avviso parte lo stesso
            log.warning("Grafico dell'avviso non disegnato: %s", e)
            return None

    async def broadcast(self, text, actions=None):
        """Avvisi a tutte le chat autorizzate, in parallelo: una chat lenta o bloccata non
        ritarda né fa perdere l'avviso alle altre. Le azioni proposte (vedi Core.notify)
        diventano pulsanti sotto il messaggio; quelle da admin solo nelle chat admin.
        Con un grafico (batteria, ripetitore muto, sensore) l'avviso arriva come foto con il testo."""
        png = await self._alert_png(actions)

        def send(chat):
            kb = alert_buttons(actions, chat in self.admins)
            if png and len(text) <= 1024:
                return self.app.bot.send_photo(chat, png, caption=text, reply_markup=kb, read_timeout=60, write_timeout=60)
            return self.app.bot.send_message(chat, text, disable_web_page_preview=True, reply_markup=kb)
        await asyncio.gather(*(
            self._deliver(chat, "Avviso", lambda chat=chat: send(chat), 6, lambda a: min(60, 10 * (a + 1)))
            for chat in self.allowed))

    async def send_file(self, data, filename, caption=""):
        """Backup: solo alle chat admin (contiene password)."""
        from telegram import InputFile
        if len(data) > self.max_file:   # Telegram lo rifiuterebbe: meglio dirlo subito
            text = (f"⚠️ Backup automatico non inviato: pesa {len(data) / 2**20:.0f} MB e Telegram accetta file fino "
                    "a 50 MB. Scarica i dati dalla pagina (Gestione → Sistema → Backup) oppure scegli con /backup "
                    "di ricevere ogni settimana solo la configurazione.")
            await asyncio.gather(*(self.app.bot.send_message(chat, text) for chat in self.admins), return_exceptions=True)
            return
        await asyncio.gather(*(
            self._deliver(chat, "Backup", lambda chat=chat: self.app.bot.send_document(
                chat, InputFile(data, filename=filename), caption=caption, read_timeout=60, write_timeout=60),
                4, lambda a: 30 * (a + 1))
            for chat in self.admins))

    def ok(self, update: Update):
        if not (update.effective_chat and update.effective_chat.id in self.allowed):
            return False
        msg = update.effective_message
        if msg and msg.date and time.time() - msg.date.timestamp() > 180:
            return False   # comando vecchio, arrivato mentre il servizio era fermo
        return True

    def admin_ok(self, chat, user):
        """Chat admin e, nei gruppi, anche chi scrive o preme il pulsante è un admin."""
        if not chat or chat.id not in self.admins:
            return False
        if getattr(chat, "type", "private") == "private":
            return True
        uid = getattr(user, "id", None)
        return uid is not None and (uid in self.admin_users or uid in self.admins)

    def is_admin(self, update: Update):
        return self.ok(update) and self.admin_ok(update.effective_chat, update.effective_user)

    # ---------- scelta del dispositivo
    def _by_name(self, action):
        async def handler(update, ctx):
            await self.pick(update, action, name=" ".join(ctx.args or []))
        return handler

    async def pick(self, update: Update, action, arg="", name=""):
        """Esegue l'azione sul dispositivo indicato per nome; se non c'è il nome e i dispositivi
        sono più di uno, chiede quale con dei pulsanti."""
        if not self.ok(update):
            return
        msg = update.effective_message
        if action in ADMIN_ACTIONS and not self.is_admin(update):
            await msg.reply_text(NOT_ADMIN)
            return
        ts = self.core.find_trackers(name)
        if not self.core.trackers():
            await msg.reply_text("Nessun dispositivo da tracciare. Aggiungilo dalla pagina web → Gestione.")
            return
        if not ts:
            names = ", ".join(t["label"] for t in self.core.trackers())
            await msg.reply_text(f"Nessun dispositivo si chiama \"{name}\". Dispositivi: {names}.")
            return
        if len(ts) == 1:
            await self.do(update.effective_chat, action, ts[0]["id"], arg)
            return
        kb = [[InlineKeyboardButton(t["label"], callback_data=f"{action}:{t['id']}:{arg}")] for t in ts]
        if action in ("pos", "last", "stats", "sens", "map") and not name:
            kb.append([InlineKeyboardButton("Tutti", callback_data=f"{action}:all:{arg}")])
        await msg.reply_text("Quale dispositivo?", reply_markup=InlineKeyboardMarkup(kb))

    async def do(self, chat, action, tid, arg=""):
        if tid == "all" and action == "map":   # una sola mappa con tutti
            await self.send_map(chat, None, int(arg or 1))
            return
        if tid == "all":
            for t in self.core.trackers():
                await self.do(chat, action, t["id"], arg)
            return
        t = self.core.db.tracker(int(tid))
        if not t:
            await chat.send_message("Dispositivo non più presente.")
            return
        if action == "pos":
            await self.position_now(chat, t)
        elif action == "last":
            await self.last_position(chat, t)
        elif action == "track":
            await self.track(chat, t)
        elif action == "stats":
            days = max(1, min(int(arg or 1), 365))
            await chat.send_message(self.stats_text(t, days), reply_markup=period_buttons("stats", t["id"], days))
        elif action == "sens":
            await chat.send_message(self.sensors_text(t))
        elif action == "route":
            await chat.send_message(self.route_text(t))
        elif action == "map":
            await self.send_map(chat, t, int(arg or 1))
        elif action == "follow":
            await self.follow_start(chat, t, int(arg or 2))
        elif action == "pause":
            self.core.db.update_tracker(t["id"], paused=1)
            self.core.audit(f"telegram:{chat.id}", "pausa tracciamento", t["label"])
            await chat.send_message(f"⏸ Tracciamento di {t['label']} sospeso.",
                                    reply_markup=_rows([_btn("▶️ Riprendi", f"a:resume:{t['id']}:")]))
        elif action == "resume":
            self.core.db.update_tracker(t["id"], paused=0)
            self.core.schedule_now(t["id"])
            self.core.audit(f"telegram:{chat.id}", "ripresa tracciamento", t["label"])
            await chat.send_message(f"▶️ Tracciamento di {t['label']} riattivato.",
                                    reply_markup=_rows([_btn("⏸ Pausa", f"a:pause:{t['id']}:")]))
        elif action == "interval":
            m = max(5, min(int(arg), 720))
            self.core.db.update_tracker(t["id"], interval_min=m)
            self.core.audit(f"telegram:{chat.id}", "intervallo", f"{t['label']}: {m} min")
            self.core.next_due[t["id"]] = time.time() + m * 60
            await chat.send_message(f"{t['label']}: posizione ogni {m} minuti.")

    # ---------- comandi
    async def start(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        cid = update.effective_chat.id
        if not self.ok(update):
            await update.effective_message.reply_text(
                f"Non sei autorizzato.\nIl tuo chat ID è {cid}: aggiungilo in "
                f"telegram.allowed_chat_ids nel config e riavvia MeshWatch.")
            return
        await update.effective_message.reply_text("MeshWatch attivo.", reply_markup=KEYBOARD)
        await self.help(update, ctx)

    async def help(self, update: Update, ctx):
        if not self.ok(update):
            return
        await update.effective_message.reply_text(
            "\n".join(f"/{c} – {d}" for c, d in COMMANDS)
            + "\n\nCon più dispositivi si può scrivere il nome dopo il comando (/dove escursionista) "
              "oppure scegliere con i pulsanti.",
            reply_markup=KEYBOARD)

    # ---------- pulsanti
    async def on_button(self, update: Update, ctx):
        q = update.callback_query
        await q.answer()
        chat = q.message.chat
        if chat.id not in self.allowed:
            return
        action, _, rest = q.data.partition(":")
        admin = self.admin_ok(chat, q.from_user)
        if action == "a":   # sotto avvisi e risposte: il pulsante resta, si può premere di nuovo
            act, _, rest = rest.partition(":")
            tid, _, arg = rest.partition(":")
            if act in ADMIN_ACTIONS and not admin:
                await chat.send_message(NOT_ADMIN)
            elif act in BUTTON_ACTIONS:
                await self.do(chat, act, tid, arg)
            return
        if action == "stop":
            await self.stop_one(chat, int(rest))
            return
        if action == "g":   # grafici: anche per i viewer, solo lettura
            kind, _, rest2 = rest.partition(":")
            days, _, ident = rest2.partition(":")
            days = max(1, min(int(days) if days.isdigit() else 1, 90))
            if kind == "menu":
                await chat.send_message("📈 Di cosa vuoi il grafico?", reply_markup=self.chart_menu(days))
            elif kind in ("r", "g", "t", "n"):
                await self.send_chart(chat, kind, ident, days)
            return
        if action in ("rep", "nodes", "updchk") and not admin:
            await chat.send_message(NOT_ADMIN)
            return
        if action == "rep":
            await self.repeater_now(chat, rest)
            return
        if action == "nodes":
            await self.refresh_all(chat)
            return
        if action in ("pos", "last", "track", "pause", "resume", "interval", "stats", "sens", "route", "follow",
                      "map"):
            if action in ADMIN_ACTIONS and not admin:
                await chat.send_message(NOT_ADMIN)
                return
            tid, _, arg = rest.partition(":")
            await q.edit_message_reply_markup(None)
            await self.do(chat, action, tid, arg)
            return
        if not admin:
            if action in ("upd", "node", "ok", "no", "fw", "bk", "fav"):
                await chat.send_message(NOT_ADMIN)
            return
        if action == "bk":
            await self.backup_button(chat, q, rest)
            return
        if action == "fav":
            await self.favorites_button(chat, q, rest)
            return
        if action == "fw":
            await self.firmware_button(chat, q, rest)
            return
        if action == "upd":
            await self.update_button(chat, q, rest)
            return
        if action == "updchk":
            await self.update_check(chat)
            return
        if action == "node":
            self.sessions[chat.id] = (rest, time.time() + 600)
            await q.edit_message_text(
                f"Terminale su {rest}. Scrivi i comandi (es. ver, clock, get radio, neighbors).\n"
                f"/fine per uscire · si chiude da solo dopo 10 minuti senza comandi.")
        elif action in ("ok", "no"):
            item = self.pending.pop(rest, None)
            if not item or item[0] != chat.id:
                await q.edit_message_text("Richiesta scaduta.")
                return
            _, node, cmd = item
            if action == "no":
                await q.edit_message_text(f"Annullato: {cmd}")
                return
            await q.edit_message_text(f"> {cmd} @ {node}\n… in attesa della risposta via radio")
            await self._exec(chat, node, cmd)
