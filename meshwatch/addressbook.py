"""Pulizia della rubrica del gateway: toglie i contatti che non si sentono da molti giorni.

La rubrica della radio ha un numero limitato di posti: quando è piena i nodi nuovi non
entrano più. Restano sempre:
- i contatti preferiti;
- quelli usati da MeshWatch (dispositivi seguiti e ripetitori configurati);
- di base anche ripetitori e room server (servono per dare un nome ai percorsi);
- quelli di cui non si sa quando sono stati sentiti l'ultima volta.

"Ultima volta sentito" è il più recente tra l'advert ricevuto dal gateway (storico dei nodi,
con l'ora del Raspberry) e l'ora scritta nell'ultimo advert dalla rubrica (ora del nodo,
ignorata se è nel futuro). Un contatto tolto rientra da solo al suo prossimo advert.
"""
import asyncio
import logging
import time
from datetime import datetime

log = logging.getLogger("meshwatch.addressbook")

DAY = 86400
RELAYS = ("ripetitore", "room server")
RUN_HOUR = 4          # pulizia automatica: di notte, quando il traffico è minimo


class AddressBook:
    def __init__(self, core):
        self.core = core
        self.db = core.db

    def settings(self):
        try:
            days = max(7, min(365, int(self.db.get("ab_clean_days", 30) or 30)))
        except ValueError:
            days = 30
        return {"enabled": self.db.get("ab_clean", "0") == "1", "days": days,
                "relays": self.db.get("ab_clean_relays", "0") == "1",
                "last_run": int(self.db.get("ab_clean_last_ts") or 0) or None,
                "last_removed": int(self.db.get("ab_clean_last_n") or 0)}

    def set_settings(self, enabled=None, days=None, relays=None):
        if enabled is not None:
            self.db.set("ab_clean", "1" if enabled else "0")
        if days is not None:
            self.db.set("ab_clean_days", max(7, min(365, int(days))))
        if relays is not None:
            self.db.set("ab_clean_relays", "1" if relays else "0")
        return self.settings()

    def _used(self):
        names = {t["contact"].lower() for t in self.db.trackers()}
        names |= {r["name"].lower() for r in self.db.repeaters()}
        return names

    def candidates(self, contacts, now=None, days=None, relays=None):
        """Contatti che la pulizia toglierebbe adesso, dal più vecchio, e quanti ne restano."""
        now = int(now or time.time())
        st = self.settings()
        days = st["days"] if days is None else days
        relays = st["relays"] if relays is None else relays
        heard = {r["key"]: r["last_seen"] for r in self.db._all("SELECT key, last_seen FROM nodes")}
        used = self._used()
        out, kept = [], {"favorite": 0, "used": 0, "relay": 0, "unknown": 0, "recent": 0}
        for c in contacts:
            key = (c.get("public_key") or "").lower()
            if not key:
                continue
            if c.get("favorite"):
                kept["favorite"] += 1
                continue
            if (c.get("name") or "").lower() in used:
                kept["used"] += 1
                continue
            if c.get("type") in RELAYS and not relays:
                kept["relay"] += 1
                continue
            adv = c.get("last_advert") or 0
            if adv > now + DAY:
                adv = 0     # orologio del nodo sbagliato: non vale
            last = max(heard.get(key) or 0, adv)
            if not last:
                kept["unknown"] += 1
                continue
            if now - last < days * DAY:
                kept["recent"] += 1
                continue
            out.append({"public_key": c["public_key"], "name": c.get("name"), "type": c.get("type"),
                        "last": last, "days": int((now - last) / DAY)})
        out.sort(key=lambda x: x["last"])
        return {"remove": out, "kept": kept, "total": len(contacts), "days": days, "relays": relays}

    async def run(self, user="automatico", notify=True, now=None):
        """Toglie i contatti dalla radio. Ritorna l'elenco di quelli tolti."""
        mesh = self.core.mesh
        if not mesh.connected:
            raise RuntimeError("radio gateway non collegata")
        plan = self.candidates(mesh.contacts(), now)
        removed, errors = [], []
        for x in plan["remove"]:
            c = mesh.contact_by_key(x["public_key"])
            if not c:
                continue
            try:
                await mesh.remove_contact(c)
                removed.append(x)
            except Exception as e:
                errors.append(f"{x['name']}: {e}")
                log.info("Contatto %s non rimosso: %s", x["name"], e)
            await asyncio.sleep(0.3)   # la radio serve anche ad altro
        now = int(now or time.time())
        self.db.set("ab_clean_last_ts", now)
        self.db.set("ab_clean_last_n", len(removed))
        if removed:
            names = ", ".join(x["name"] or x["public_key"][:8] for x in removed[:15])
            more = f" (+{len(removed) - 15})" if len(removed) > 15 else ""
            self.core.audit(user, "pulizia rubrica", f"{len(removed)} contatti: {names}{more}")
            if notify:
                await self.core.notify(
                    f"🧹 Rubrica del gateway: tolti {len(removed)} contatti non sentiti da più di {plan['days']} "
                    f"giorni: {names}{more}. I preferiti restano; un contatto tolto rientra al suo prossimo advert.")
        return {"removed": removed, "errors": errors, "kept": plan["kept"], "total": plan["total"]}

    def due(self, now=None):
        """Pulizia automatica: una volta al giorno, dalle 4 di notte."""
        st = self.settings()
        if not st["enabled"]:
            return False
        dt = datetime.fromtimestamp(now or time.time())
        if dt.hour < RUN_HOUR:
            return False
        return self.db.get("ab_clean_day") != dt.strftime("%Y-%m-%d")

    async def tick(self, now=None):
        if not self.due(now) or not self.core.mesh.connected:
            return None
        self.db.set("ab_clean_day", datetime.fromtimestamp(now or time.time()).strftime("%Y-%m-%d"))
        return await self.run(now=now)

    async def loop(self, every=600):
        await asyncio.sleep(120)
        while True:
            try:
                await self.tick()
            except Exception as e:
                log.exception("Pulizia della rubrica: %s", e)
            await asyncio.sleep(every)
