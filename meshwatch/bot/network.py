"""MeshWatch — bot Telegram, rete: nodi, grafici, interrogazioni, preferiti del gateway e terminale."""
import asyncio
import secrets
import time

from telegram.error import BadRequest
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update

from .. import charts, graphs
from ..core import is_dangerous
from .common import (FAV_PAGE, KEYBOARD, NODES_BUTTONS, NOT_ADMIN, NO_PIL, PERIODS, _btn, _rows, fmt_ts,
                     fmt_uptime, log, period_text, traffic_text)


class NetworkMixin:
    async def nodes(self, update: Update, ctx):
        if self.ok(update):
            await update.effective_message.reply_text(self.nodes_text(),
                                                      reply_markup=NODES_BUTTONS if self.is_admin(update) else None)

    @staticmethod
    def repeater_line(r):
        s = r["status"]
        head = "🟢" if r["last_ok"] else ("🔴" if r["last_poll"] else "⚪")
        if not s:
            return f"{head} {r['name']}: nessun dato"
        line = (f"{head} {r['name']}: {(s['bat_mv'] or 0) / 1000:.2f} V · up {fmt_uptime(s['uptime'])}"
                f" · rumore {s['noise']} dBm · SNR {s['snr']} · {fmt_ts(s['ts'])}")
        traffic = traffic_text(r.get("history"))
        return line + (f"\n   📶 {traffic}" if traffic else "")

    def nodes_text(self):
        st = self.core.state()
        lines = ["📡 Stato", f"Radio gateway: {'collegata' if st['radio_connected'] else 'NON collegata'}"]
        for t in st["trackers"]:
            lines.append(f"\n{t['label']}: ultima risposta {fmt_ts(t['last_ok'])}"
                         f"{' · IN PAUSA' if t['paused'] else ''} · ogni {t['interval_min']} min")
        if st["repeaters"]:
            lines.append("")
        for r in st["repeaters"]:
            lines.append(self.repeater_line(r))
        return "\n".join(lines)

    async def network_cmd(self, update: Update, ctx):
        if not self.ok(update):
            return
        # la rubrica vive nella radio: si legge qui, i calcoli (solo database) in un thread
        contacts = self.core.mesh.contacts() if self.core.mesh.connected else []
        text = await asyncio.to_thread(self.core.netstats.telegram_text, contacts)
        await update.effective_message.reply_text(text, reply_markup=KEYBOARD)

    # ---------- grafici (/grafico)
    def chart_menu(self, days=1):
        items = graphs.targets(self.core)
        return _rows([_btn(label, f"g:{kind}:{days}:{ident}") for kind, ident, label in items], per_row=2)

    @staticmethod
    def chart_buttons(kind, ident, days):
        periods = [_btn("📅 " + ("24 ore" if d == 1 else f"{d} giorni"), f"g:{kind}:{d}:{ident}")
                   for d in PERIODS if d != days]
        return InlineKeyboardMarkup([periods, [_btn("📈 Altri grafici", "g:menu:1:")]])

    async def chart_cmd(self, update: Update, ctx):
        if not self.ok(update):
            return
        msg = update.effective_message
        if not charts.available():
            await msg.reply_text(NO_PIL.replace("Per la mappa", "Per i grafici"))
            return
        args = list(ctx.args or []) if ctx else []
        days = 1
        if args and args[0].isdigit():
            days = int(args.pop(0))
        elif args and args[-1].isdigit():
            days = int(args.pop())
        days = max(1, min(days, 90))
        name = " ".join(args)
        if not name:
            await msg.reply_text(f"📈 Di cosa vuoi il grafico? ({period_text(days)}; con /grafico nome 7 per una "
                                 "settimana)", reply_markup=self.chart_menu(days))
            return
        hit = graphs.find(self.core, name)
        if not hit:
            await msg.reply_text(f"Non trovo \"{name}\". Scegli qui sotto:", reply_markup=self.chart_menu(days))
            return
        await self.send_chart(update.effective_chat, hit[0], hit[1], days)

    def _chart_ident(self, kind, ident):
        """Il pulsante tronca i nomi lunghi a 64 byte: si ritrova il ripetitore dall'inizio del nome."""
        if kind == "r" and not self.core.db.repeater(ident):
            return next((r["name"] for r in self.core.db.repeaters() if r["name"].startswith(ident)), None)
        if kind == "t" and not (ident.isdigit() and self.core.db.tracker(int(ident))):
            return None
        return ident

    async def send_chart(self, chat, kind, ident, days):
        ident = self._chart_ident(kind, ident)
        if ident is None:
            await chat.send_message("Non più presente. /grafico per scegliere.")
            return
        await self._busy(chat)
        contacts = self.core.mesh.contacts() if self.core.mesh.connected else []
        try:
            title, png = await asyncio.to_thread(graphs.render, self.core, kind, ident, days, None, contacts)
        except Exception as e:
            log.exception("Grafico non disegnato: %s", e)
            await chat.send_message("❌ Grafico non disegnato: " + str(e))
            return
        kb = self.chart_buttons(kind, ident, days)
        if not png:
            await chat.send_message(f"{title}: nessun dato nelle {period_text(days)}.", reply_markup=kb)
            return
        caption = f"{title} – {period_text(days)}"
        if kind == "r":
            f = None
            try:
                f = self.core.solar.forecast(ident, None, contacts)
            except Exception as e:
                log.info("Previsione solare per il grafico: %s", e)
            line = self.core.solar.text_line(f)
            if line:
                caption += "\n" + line
        await self._photo(chat, png, caption, reply_markup=kb)

    async def refresh_nodes(self, update: Update, ctx):
        if not self.ok(update):
            return
        if not self.is_admin(update):
            await update.effective_message.reply_text(NOT_ADMIN)
            return
        await self.refresh_all(update.effective_chat)

    async def refresh_all(self, chat):
        await chat.send_message("Interrogo i ripetitori…")
        await self.core.poll_repeaters()
        await chat.send_message(self.nodes_text(), reply_markup=NODES_BUTTONS)

    async def repeater_now(self, chat, name):
        """Pulsante sotto l'avviso "ripetitore muto": lo interroga subito."""
        if not self.core.db.repeater(name):
            await chat.send_message(f"{name} non è più tra i ripetitori configurati.")
            return
        if not self.core.mesh.connected:
            await chat.send_message("Radio gateway non collegata: non posso interrogare il ripetitore.")
            return
        await chat.send_message(f"Interrogo {name}… (può volerci un minuto)")
        st = await self.core.poll_repeater(name)
        r = next((x for x in self.core.state()["repeaters"] if x["name"] == name), None)
        await chat.send_message((self.repeater_line(r) if r else name)
                                + ("" if st is not None else "\n❌ Non ha risposto."))

    async def advert(self, update: Update, ctx):
        if not self.ok(update):
            return
        if not self.is_admin(update):
            await update.effective_message.reply_text(NOT_ADMIN)
            return
        await self.core.mesh.send_advert()
        self.core.audit(f"telegram:{update.effective_chat.id}", "advert gateway")
        await update.effective_message.reply_text("Advert inviato.")

    # ---------- preferiti del gateway
    def favorites_view(self, chat_id, page=0):
        """Testo e pulsanti di /preferiti: prima i preferiti, poi i contatti sentiti più di recente.
        Ogni pulsante mette o toglie il contatto dai preferiti della radio gateway."""
        q = self.fav_query.get(chat_id, "")
        allc = self.core.mesh.contacts()
        favs = [c for c in allc if c["favorite"]]
        lst = [c for c in allc if not q or q in c["name"].lower() or c["public_key"].startswith(q)]
        lst.sort(key=lambda c: (not c["favorite"], -(c["last_advert"] or 0)))
        pages = max(1, -(-len(lst) // FAV_PAGE))
        page = max(0, min(page, pages - 1))
        text = "⭐ Preferiti del gateway: " + (", ".join(c["name"] for c in favs) if favs else "nessuno")
        if q:
            text += f"\nRicerca: \"{q}\" ({len(lst)} contatt{'o' if len(lst) == 1 else 'i'})"
        if not lst:
            text += "\n\n" + ("Nessun contatto corrisponde alla ricerca." if q else "La rubrica del gateway è vuota.")
            return text, None
        text += ("\n\nTocca un contatto per metterlo o toglierlo dai preferiti (★ = preferito)."
                 "\nI preferiti non vengono mai tolti dalla pulizia della rubrica.")
        if pages > 1:
            text += f"\nPagina {page + 1} di {pages}."
        rows = [[_btn(("★ " if c["favorite"] else "☆ ") + f"{c['name']} · {c['type']}",
                      f"fav:t:{page}:{c['public_key'][:16]}")]
                for c in lst[page * FAV_PAGE:(page + 1) * FAV_PAGE]]
        nav = []
        if page > 0:
            nav.append(_btn("◀ Indietro", f"fav:p:{page - 1}"))
        if page < pages - 1:
            nav.append(_btn("Avanti ▶", f"fav:p:{page + 1}"))
        if nav:
            rows.append(nav)
        return text, InlineKeyboardMarkup(rows)

    async def favorites_cmd(self, update: Update, ctx):
        if not self.ok(update):
            return
        msg = update.effective_message
        if not self.is_admin(update):
            await msg.reply_text(NOT_ADMIN)
            return
        if not self.core.mesh.connected:
            await msg.reply_text("Radio non collegata: la rubrica del gateway non è disponibile.")
            return
        chat = update.effective_chat
        self.fav_query[chat.id] = " ".join(ctx.args or []).strip().lower()
        text, kb = self.favorites_view(chat.id)
        await msg.reply_text(text, reply_markup=kb)

    async def favorites_button(self, chat, q, rest):
        what, _, rest = rest.partition(":")
        page, _, key = rest.partition(":")
        page = int(page) if page.isdigit() else 0
        if not self.core.mesh.connected:
            await chat.send_message("Radio non collegata: la rubrica del gateway non è disponibile.")
            return
        if what == "t":
            c = self.core.mesh.contact_by_key(key)
            if not c:
                await chat.send_message("Contatto non più nella rubrica del gateway.")
            else:
                on = not bool((c.get("flags") or 0) & 1)
                name = c.get("adv_name", "?")
                try:
                    await self.core.mesh.set_favorite(c, on)
                except Exception as e:
                    await chat.send_message(f"{name}: preferito non cambiato ({e}).")
                    return
                self.core.audit(f"telegram:{chat.id}", "contatto preferito" if on else "contatto non più preferito", name)
        text, kb = self.favorites_view(chat.id, page)
        try:
            await q.edit_message_text(text, reply_markup=kb)
        except BadRequest:   # messaggio uguale a prima: niente da cambiare
            pass

    # ---------- terminale
    async def term_start(self, update: Update, ctx):
        if not self.ok(update):
            return
        if not self.is_admin(update):
            await update.effective_message.reply_text(NOT_ADMIN)
            return
        reps = [r["name"] for r in self.core.db.repeaters()]
        if not reps:
            await update.effective_message.reply_text("Nessun ripetitore configurato.")
            return
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(n, callback_data="node:" + n[:50])] for n in reps])
        await update.effective_message.reply_text("Terminale: scegli il ripetitore.", reply_markup=kb)

    async def term_end(self, update: Update, ctx):
        if self.is_admin(update) and self.sessions.pop(update.effective_chat.id, None):
            await update.effective_message.reply_text("Terminale chiuso.", reply_markup=KEYBOARD)

    async def term_text(self, update: Update, ctx):
        chat = update.effective_chat.id
        sess = self.sessions.get(chat)
        if not self.is_admin(update) or not sess:
            return
        node, exp = sess
        if time.time() > exp:
            self.sessions.pop(chat, None)
            await update.effective_message.reply_text("Sessione scaduta. /terminale per riaprirla.")
            return
        self.sessions[chat] = (node, time.time() + 600)
        cmd = (update.effective_message.text or "").strip()
        if is_dangerous(cmd):
            tok = secrets.token_hex(4)
            self.pending[tok] = (chat, node, cmd)
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Conferma", callback_data="ok:" + tok),
                                        InlineKeyboardButton("✖ Annulla", callback_data="no:" + tok)]])
            await update.effective_message.reply_text(f"⚠️ \"{cmd}\" modifica o riavvia {node}. Confermi?", reply_markup=kb)
            return
        await update.effective_message.reply_text(f"> {cmd} @ {node}\n… in attesa della risposta via radio")
        await self._exec(update.effective_chat, node, cmd)

    async def _exec(self, chat_obj, node, cmd):
        try:
            reply = await self.core.run_cli(node, cmd, f"telegram:{chat_obj.id}")
            text = reply if reply is not None else "(nessuna risposta: ripetitore non raggiungibile o password errata)"
        except Exception as e:
            text = f"Errore: {e}"
        await chat_obj.send_message(f"{node}:\n{text}")
