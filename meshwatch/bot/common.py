"""MeshWatch — costanti, pulsanti e funzioni di servizio del bot Telegram."""
import logging
import time
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup


log = logging.getLogger("meshwatch.bot")

BTN_POS, BTN_LAST, BTN_TRACK, BTN_NODES = "📍 Posizione ora", "🕓 Ultima posizione", "🧭 Traccia oggi", "📡 Nodi"
BTN_MAP, BTN_FOLLOW, BTN_STATS = "🗺 Mappa", "👣 Segui 2 ore", "📊 Statistiche"
BTN_REPORT, BTN_SYSTEM, BTN_NET = "📝 Riepilogo", "🖥 Sistema", "📶 Rete"
BTN_CHART = "📈 Grafici"
# "Traccia oggi" non è più sulla tastiera (la mappa la mostra meglio) ma il pulsante funziona
# ancora per chi ha la tastiera vecchia; /traccia resta nel menu
KEYBOARD = ReplyKeyboardMarkup(
    [[KeyboardButton(BTN_POS), KeyboardButton(BTN_LAST)],
     [KeyboardButton(BTN_MAP), KeyboardButton(BTN_FOLLOW)],
     [KeyboardButton(BTN_STATS), KeyboardButton(BTN_CHART), KeyboardButton(BTN_REPORT)],
     [KeyboardButton(BTN_NODES), KeyboardButton(BTN_NET), KeyboardButton(BTN_SYSTEM)]],
    resize_keyboard=True)
KEYBOARD_VERSION = "4"
KEYBOARD_NEWS = ("🆕 Nuovo pulsante 📈 Grafici (anche /grafico): batteria, rumore, segnale e traffico di ripetitori, "
                 "gateway, dispositivi e rete, come immagine, per 24 ore, 7 o 30 giorni. Gli avvisi di batteria "
                 "bassa, ripetitore muto e sensori arrivano con il grafico delle ultime 48 ore. In 📶 Rete ci sono "
                 "anche la salute dei ripetitori, i punti critici e, per i ripetitori solari, il sole previsto.")
NODES_BUTTONS = InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Interroga i ripetitori", callback_data="nodes:refresh")]])
NO_PIL = ("Per la mappa serve la libreria Pillow: aggiorna MeshWatch dalla pagina "
          "(Gestione → Sistema → Aggiornamento programma) oppure installala con  venv/bin/pip install Pillow")


COMMANDS = [
    ("posizione", "chiede adesso la posizione (anche: /posizione nome)"),
    ("dove", "ultima posizione ricevuta di un dispositivo"),
    ("traccia", "posizioni delle ultime 12 ore"),
    ("segui", "posizione in diretta per qualche ora: /segui 2"),
    ("basta", "smette di mandare la posizione in diretta"),
    ("mappa", "mappa con la traccia: /mappa 7 per una settimana"),
    ("stats", "km, movimento e risposte: /stats 7 per una settimana"),
    ("sensori", "ultimi valori dei sensori"),
    ("percorso", "ripetitori attraversati dall'ultima risposta"),
    ("nodi", "stato di dispositivi e ripetitori"),
    ("rete", "statistiche della rete: salute dei ripetitori, punti critici, nodi nuovi e spariti"),
    ("grafico", "grafici di ripetitori, gateway, dispositivi e rete: /grafico Rip-Monte 7"),
    ("aggiorna", "interroga subito i ripetitori"),
    ("sistema", "stato del Raspberry, della radio e del database"),
    ("riepilogo", "riepilogo della giornata; /riepilogo 21:00 ogni sera, /riepilogo no"),
    ("settimana", "la settimana della rete confrontata con quella prima"),
    ("intervallo", "ogni quanti minuti chiedere la posizione: /intervallo 30"),
    ("pausa", "sospende il tracciamento"),
    ("riprendi", "riattiva il tracciamento"),
    ("preferiti", "preferiti del gateway: scegli i contatti (anche /preferiti nome)"),
    ("advert", "il gateway si annuncia sulla mesh"),
    ("aggiornamento", "nuova versione di MeshWatch: controlla e installa"),
    ("firmware", "firmware MeshCore: aggiorna il gateway, versioni dei ripetitori"),
    ("backup", "backup della configurazione o dei dati, backup settimanale"),
    ("terminale", "comandi CLI ai ripetitori"),
    ("aiuto", "elenco dei comandi"),
]
FOLLOW_MAX_H = 8
# azioni che cambiano qualcosa: come sulla pagina, solo admin (le altre sono da viewer)
ADMIN_ACTIONS = {"pause", "resume", "interval"}
NOT_ADMIN = "Solo le chat admin possono farlo."
TG_MAX_FILE = 50 * 2**20   # limite di Telegram per i file mandati da un bot
BACKUP_BUTTONS = (("configurazione", "⚙️ Configurazione"), ("dati", "🗄️ Dati"), ("completo", "📦 Completo"))
FOLLOW_HOURS = (1, 2, 4, 8)   # durate proposte con i pulsanti sotto la posizione in diretta
PERIODS = (1, 7, 30)          # periodi proposti con i pulsanti sotto mappa e statistiche
# azioni dei pulsanti "a:azione:id:arg" sotto avvisi e risposte: restano sul messaggio dopo l'uso
BUTTON_ACTIONS = ("pos", "last", "pause", "resume", "interval", "stats", "sens", "route", "follow", "map")
FAV_PAGE = 8            # contatti per pagina in /preferiti
REPORT_WINDOW_MIN = 30   # riepilogo automatico: se a quell'ora il servizio era fermo, lo manda entro 30 min


def thin(seq, n):
    """Al massimo n elementi a intervalli regolari, sempre con il primo e l'ultimo."""
    if len(seq) <= n:
        return list(seq)
    step = (len(seq) - 1) / (n - 1)
    return [seq[round(i * step)] for i in range(n)]


def period_text(days):
    return "ultime 24 ore" if days == 1 else f"ultimi {days} giorni"


def _btn(label, data):
    return InlineKeyboardButton(label, callback_data=data[:64])   # Telegram: al massimo 64 byte


def _rows(buttons, per_row=2):
    return InlineKeyboardMarkup([buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]) if buttons else None


def period_buttons(action, tid, current):
    """Sotto mappa e statistiche: gli altri periodi, senza riscrivere /mappa 7."""
    return InlineKeyboardMarkup([[_btn("📅 " + ("24 ore" if d == 1 else f"{d} giorni"), f"a:{action}:{tid}:{d}")
                                  for d in PERIODS if d != current]])


def position_buttons(t):
    tid = t["id"]
    return InlineKeyboardMarkup([[_btn("🔄 Di nuovo", f"a:pos:{tid}:"), _btn("🗺 Mappa", f"a:map:{tid}:1"),
                                  _btn("👣 Segui", f"a:follow:{tid}:2")]])


def follow_buttons(t, hours):
    tid = t["id"]
    return _rows([_btn("⏹ Basta", f"stop:{tid}")]
                 + [_btn(f"⏱ {h} or{'a' if h == 1 else 'e'}", f"a:follow:{tid}:{h}") for h in FOLLOW_HOURS if h != hours],
                 per_row=4)


def alert_buttons(actions, admin):
    """Pulsanti per le azioni proposte con un avviso (vedi Core.notify). Quelle solo per
    admin (pausa, intervallo, interroga il ripetitore, installa) non compaiono nelle altre chat."""
    out = []
    for a in actions or []:
        kind = a[0]
        if kind in ("pause", "interval", "rep", "upd") and not admin:
            continue
        if kind == "pos":
            out.append(_btn("📍 Riprova ora", f"a:pos:{a[1]}:"))
        elif kind == "last":
            out.append(_btn("🕓 Ultima posizione", f"a:last:{a[1]}:"))
        elif kind == "pause":
            out.append(_btn("⏸ Pausa", f"a:pause:{a[1]}:"))
        elif kind == "interval":
            out.append(_btn(f"⏱ Ogni {a[2]} min", f"a:interval:{a[1]}:{a[2]}"))
        elif kind == "sens":
            out.append(_btn("🌡️ Sensori", f"a:sens:{a[1]}:"))
        elif kind == "rep":
            out.append(_btn("🔄 Interroga ora", f"rep:{a[1]}"))
        elif kind == "upd" and admin:
            out.append(_btn("⬆️ Installa", "updchk"))
    return _rows(out)


class _Chat:
    """Chat raggiunta solo con l'ID (riepilogo automatico): stessi metodi della chat di un messaggio."""

    def __init__(self, bot, cid):
        self.bot, self.id = bot, cid

    async def send_message(self, text, **kw):
        return await self.bot.send_message(self.id, text, **kw)

    async def send_photo(self, photo, **kw):
        return await self.bot.send_photo(self.id, photo, **kw)

    async def send_action(self, action):
        return await self.bot.send_chat_action(self.id, action)


def fmt_ts(ts):
    if not ts:
        return "mai"
    d = datetime.fromtimestamp(ts)
    ago = int((time.time() - ts) / 60)
    ago_s = f"{ago} min fa" if ago < 120 else f"{ago // 60} ore fa"
    return f"{d.strftime('%d/%m %H:%M')} ({ago_s})"


def fmt_uptime(s):
    if not s:
        return "-"
    d, r = divmod(int(s), 86400)
    return f"{d}g {r // 3600}h"


def traffic_text(history):
    """Traffico del ripetitore tra le ultime due letture: pacchetti all'ora e airtime.
    I contatori ripartono da zero al riavvio: in quel caso non si calcola nulla."""
    s = history[-1] if history else None
    if not s:
        return ""
    def tot(*keys):
        v = [s.get(k) for k in keys]
        return None if any(x is None for x in v) else sum(v)
    parts = []
    if s.get("nb_recv") is not None:
        parts.append(f"Rx {s['nb_recv']} · Tx {s['nb_sent']}")
    if s.get("sent_flood") is not None:
        parts.append(f"flood/diretti Tx {s['sent_flood']}/{s['sent_direct']}")
    dups = tot("flood_dups", "direct_dups")
    if dups is not None:
        parts.append(f"duplicati {dups}")
    if s.get("recv_errors"):
        parts.append(f"errori {s['recv_errors']}")
    if s.get("full_evts"):
        parts.append(f"coda piena {s['full_evts']}")
    if len(history) >= 2:
        a, b = history[-2], history[-1]
        dt = b["ts"] - a["ts"]
        rebooted = (a.get("uptime") or 0) > (b.get("uptime") or 0)
        def rate(key, scale):
            if dt <= 0 or rebooted or a.get(key) is None or b.get(key) is None or b[key] < a[key]:
                return None
            return (b[key] - a[key]) / dt * scale
        rx, tx, air = rate("nb_recv", 3600), rate("nb_sent", 3600), rate("airtime", 100)
        r = []
        if rx is not None and tx is not None:
            r.append(f"{rx:.0f} Rx/h, {tx:.0f} Tx/h")
        if air is not None:
            r.append(f"airtime TX {air:.1f}%")
        if r:
            parts.append("ultimo periodo: " + ", ".join(r))
    return " · ".join(parts)
