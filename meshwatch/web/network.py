"""Rete: mappa della rete, copertura, statistiche, ripetitori solari, avvisi, ripetitori,
gateway, rubrica, firmware MeshCore e terminale dei ripetitori."""
import asyncio
import time

from fastapi import Depends, HTTPException

from ..core import is_dangerous, parse_hhmm
from .models import (
    CliIn,
    NodeAlertsIn,
    RepeaterIn,
    FirmwareIn,
    FirmwareScheduleIn,
    GatewayIn,
    FavoriteIn,
    ContactSettingsIn,
    AutoAddIn,
    CleanupIn,
    SolarIn,
    AlertChartsIn,
)


def register(app, c):
    """Rotte di quest'area. c: contesto comune creato da create_app (vedi common.Ctx)."""
    core, db, audit, viewer, admin, get_tracker = c.core, c.db, c.audit, c.viewer, c.admin, c.get_tracker

    # ---------- mappa della rete
    @app.get("/api/network")
    async def network(u=Depends(viewer)):
        return core.network()

    @app.get("/api/coverage")
    async def coverage(days: int = 30, tracker: int | None = None, cell: int = 250, u=Depends(viewer)):
        if tracker is not None:
            get_tracker(tracker)
        return await asyncio.to_thread(core.coverage, max(1, min(days, 365)), tracker, max(50, min(cell, 5000)))

    @app.post("/api/network/neighbours")
    async def network_refresh(u=Depends(admin)):
        if not core.mesh.connected:
            raise HTTPException(503, "radio gateway non collegata")
        res = {}
        for r in db.repeaters():
            res[r["name"]] = await core.poll_neighbours(r["name"], force=True) is not None
        audit(u, "vicini dei ripetitori aggiornati")
        return {"ok": True, "result": res}

    # ---------- statistiche della rete
    @app.get("/api/stats")
    async def stats(days: int = 30, u=Depends(viewer)):
        contacts = core.mesh.contacts() if core.mesh.connected else []
        return await asyncio.to_thread(core.netstats.all, days, contacts)

    @app.get("/api/stats/node/{key}")
    async def stats_node(key: str, days: int = 30, u=Depends(viewer)):
        key = key.strip().lower()
        if not (12 <= len(key) <= 64) or any(ch not in "0123456789abcdef" for ch in key):
            raise HTTPException(400, "chiave non valida")
        contacts = core.mesh.contacts() if core.mesh.connected else []
        r = await asyncio.to_thread(core.netstats.node_detail, key, max(1, min(days, 90)), contacts)
        if not r:
            raise HTTPException(404, "nodo non trovato nello storico")
        return r

    @app.get("/api/alerts/nodes")
    async def node_alerts_info(u=Depends(admin)):
        return core.netstats.alert_settings()

    @app.put("/api/alerts/nodes")
    async def node_alerts_set(body: NodeAlertsIn, u=Depends(admin)):
        st = core.netstats.set_alert_settings(body.new, body.gone, body.gone_h)
        gone = {"off": "spenti", "repeaters": "solo ripetitori", "all": "tutti i nodi"}[st["gone"]]
        audit(u, "avvisi nodi", f"nuovi {'sì' if st['new'] else 'no'}, spariti: {gone} dopo {st['gone_h']} ore")
        return st

    # ---------- ripetitori solari: previsione con il meteo (Gestione → Rete)
    def solar_info():
        contacts = core.mesh.contacts() if core.mesh.connected else []
        out = core.solar.settings()
        out["repeaters"] = []
        for r in db.repeaters():
            f = core.solar.forecast(r["name"], None, contacts) if out["enabled"] else None
            out["repeaters"].append({"name": r["name"], "solar": core.solar.is_solar(r["name"]),
                                     "position": core.solar.position(r["name"], contacts) is not None,
                                     "forecast": f})
        return out

    @app.get("/api/solar")
    async def solar_get(u=Depends(admin)):
        return await asyncio.to_thread(solar_info)

    @app.put("/api/solar")
    async def solar_set(body: SolarIn, u=Depends(admin)):
        st = core.solar.set_settings(body.enabled, body.alerts)
        audit(u, "previsione solare", ("attiva" if st["enabled"] else "spenta")
              + (", avvisi sì" if st["alerts"] else ", avvisi no"))
        return await asyncio.to_thread(solar_info)

    @app.post("/api/solar/refresh")
    async def solar_refresh(u=Depends(admin)):
        contacts = core.mesh.contacts() if core.mesh.connected else []
        done = 0
        for r in db.repeaters():
            pos = core.solar.position(r["name"], contacts)
            if pos and core.solar.is_solar(r["name"]) and await core.solar.refresh_place(*pos, force=True):
                done += 1
        return {"ok": True, "updated": done, **(await asyncio.to_thread(solar_info))}

    # ---------- grafico sotto gli avvisi di Telegram
    @app.get("/api/alerts/charts")
    async def alert_charts_get(u=Depends(admin)):
        return {"enabled": db.get("tg_alert_charts", "1") == "1"}

    @app.put("/api/alerts/charts")
    async def alert_charts_set(body: AlertChartsIn, u=Depends(admin)):
        db.set("tg_alert_charts", "1" if body.enabled else "0")
        audit(u, "grafico negli avvisi", "sì" if body.enabled else "no")
        return {"enabled": body.enabled}
    # ---------- ripetitori
    @app.post("/api/repeaters/poll")
    async def poll_repeaters(u=Depends(admin)):
        res = await core.poll_repeaters()
        return {"ok": True, "result": {k: v is not None for k, v in res.items()}}

    @app.post("/api/repeaters")
    async def set_repeater(body: RepeaterIn, u=Depends(admin)):
        old = db.repeater(body.name)
        # password vuota in modifica = lascia quella che c'era
        pw = body.password if (body.password or not old) else old["password"]
        db.set_repeater(body.name, pw)
        audit(u, "ripetitore modificato" if old else "ripetitore aggiunto", body.name)
        return {"ok": True}

    @app.delete("/api/repeaters/{name}")
    async def delete_repeater(name: str, u=Depends(admin)):
        db.delete_repeater(name)
        audit(u, "ripetitore rimosso", name)
        return {"ok": True}
    # ---------- gateway
    @app.get("/api/gateway")
    async def gateway(hours: int = 24, u=Depends(admin)):
        if not core.mesh.connected:
            raise HTTPException(503, "radio gateway non collegata")
        g = await core.mesh.gateway_info()
        since = int(time.time()) - max(1, min(hours, 24 * 30)) * 3600
        return {**g, "history": await asyncio.to_thread(db.gateway_history, since)}

    @app.post("/api/gateway")
    async def gateway_set(body: GatewayIn, u=Depends(admin)):
        if core.firmware.busy:
            raise HTTPException(409, "aggiornamento del firmware in corso")
        if not core.mesh.connected:
            raise HTTPException(503, "radio gateway non collegata")
        cur = await core.mesh.gateway_info()
        if body.tx_power is not None and cur.get("max_tx_power") and body.tx_power > cur["max_tx_power"]:
            raise HTTPException(400, f"potenza massima {cur['max_tx_power']} dBm")
        radio = None
        r = (body.radio_freq, body.radio_bw, body.radio_sf, body.radio_cr)
        if any(v is not None for v in r):
            if any(v is None for v in r):
                raise HTTPException(400, "parametri radio incompleti")
            if body.radio_bw not in (7.8, 10.4, 15.6, 20.8, 31.25, 41.7, 62.5, 125, 250, 500):
                raise HTTPException(400, "bandwidth non valida")
            changed = (r != (cur.get("radio_freq"), cur.get("radio_bw"), cur.get("radio_sf"), cur.get("radio_cr")))
            if changed and not body.confirm_radio:
                raise HTTPException(400, "conferma richiesta per cambiare i parametri radio")
            radio = r if changed else None
        if (body.lat is None) != (body.lon is None):
            raise HTTPException(400, "servono sia latitudine sia longitudine")
        errors = await core.mesh.gateway_set(
            name=body.name if body.name and body.name != cur.get("name") else None,
            lat=body.lat, lon=body.lon, share_location=body.share_location,
            tx_power=body.tx_power if body.tx_power != cur.get("tx_power") else None,
            radio=radio)
        audit(u, "gateway configurato", ", ".join(f"{k}={v}" for k, v in body.model_dump(exclude_none=True).items()
                                                   if k != "confirm_radio")
              + (" — errori: " + ", ".join(errors) if errors else ""))
        if errors:
            raise HTTPException(500, "non applicato: " + ", ".join(errors))
        return {"ok": True, "radio_changed": radio is not None}

    # ---------- rubrica del gateway
    def need_radio():
        if not core.mesh.connected:
            raise HTTPException(503, "radio gateway non collegata")

    def get_contact(key):
        need_radio()
        c = core.mesh.contact_by_key(key)
        if not c:
            raise HTTPException(404, "contatto non trovato")
        return c

    def contact_uses(name):
        uses = [f"dispositivo {t['label']}" for t in db.trackers() if t["contact"].lower() == name.lower()]
        uses += [f"ripetitore {r['name']}" for r in db.repeaters() if r["name"].lower() == name.lower()]
        return uses

    @app.get("/api/contacts")
    async def contacts_list(u=Depends(admin)):
        need_radio()
        out = []
        contacts = core.mesh.contacts()
        for c in contacts:
            out.append({**c, "used_by": contact_uses(c["name"]),
                        "route": [n["name"] or n["hash"] for n in core.resolve_path(c.get("path"), contacts)]})
        si = core.mesh.self_info()
        return {"contacts": out, "pending": core.mesh.pending_contacts(),
                "manual_add": bool(si.get("manual_add_contacts")),
                "autoadd": await core.mesh.autoadd()}

    @app.post("/api/contacts/refresh")
    async def contacts_refresh(u=Depends(admin)):
        need_radio()
        await core.mesh.refresh_contacts()
        return {"ok": True}

    async def contact_action(u, label, c, coro):
        try:
            await coro
        except (RuntimeError, ValueError) as e:
            raise HTTPException(400, str(e))
        audit(u, label, c.get("adv_name") or c.get("name", ""))
        return {"ok": True}

    @app.post("/api/contacts/{key}/reset_path")
    async def contact_reset_path(key: str, u=Depends(admin)):
        c = get_contact(key)
        return await contact_action(u, "percorso contatto azzerato", c, core.mesh.reset_contact_path(c))

    @app.post("/api/contacts/{key}/favorite")
    async def contact_favorite(key: str, body: FavoriteIn, u=Depends(admin)):
        c = get_contact(key)
        return await contact_action(u, "contatto preferito" if body.on else "contatto non più preferito",
                                    c, core.mesh.set_favorite(c, body.on))

    @app.delete("/api/contacts/{key}")
    async def contact_remove(key: str, force: bool = False, u=Depends(admin)):
        c = get_contact(key)
        uses = contact_uses(c.get("adv_name", ""))
        if uses and not force:
            raise HTTPException(409, "usato da: " + ", ".join(uses))
        return await contact_action(u, "contatto rimosso dal gateway", c, core.mesh.remove_contact(c))

    # pulizia della rubrica: mai i preferiti né i contatti usati da dispositivi e ripetitori
    def cleanup_info():
        st = core.addressbook.settings()
        st["preview"] = core.addressbook.candidates(core.mesh.contacts()) if core.mesh.connected else None
        return st

    @app.get("/api/contacts/cleanup")
    async def cleanup_get(u=Depends(admin)):
        return cleanup_info()

    @app.put("/api/contacts/cleanup")
    async def cleanup_set(body: CleanupIn, u=Depends(admin)):
        st = core.addressbook.set_settings(body.enabled, body.days, body.relays)
        audit(u, "pulizia rubrica", ("automatica ogni notte" if st["enabled"] else "solo a mano")
              + f", contatti non sentiti da {st['days']} giorni" + (", anche ripetitori" if st["relays"] else ""))
        return cleanup_info()

    @app.post("/api/contacts/cleanup/run")
    async def cleanup_run(u=Depends(admin)):
        need_radio()
        try:
            res = await core.addressbook.run(user=u["username"], notify=False)
        except RuntimeError as e:
            raise HTTPException(400, str(e))
        if not res["removed"]:
            audit(u, "pulizia rubrica", "nessun contatto da togliere")
        return res

    @app.post("/api/contacts/pending/{key}")
    async def contact_add_pending(key: str, u=Depends(admin)):
        need_radio()
        c = next((x for x in core.mesh.pending_contacts() if x["public_key"] == key), None)
        if not c:
            raise HTTPException(404, "nodo non più in attesa")
        return await contact_action(u, "contatto aggiunto al gateway", c, core.mesh.add_pending(key))

    @app.put("/api/contacts/settings")
    async def contact_settings(body: ContactSettingsIn, u=Depends(admin)):
        need_radio()
        try:
            await core.mesh.set_manual_add(body.manual_add)
        except RuntimeError as e:
            raise HTTPException(400, str(e))
        audit(u, "aggiunta contatti", "manuale" if body.manual_add else "automatica")
        return {"ok": True}

    @app.put("/api/contacts/autoadd")
    async def contact_autoadd(body: AutoAddIn, u=Depends(admin)):
        need_radio()
        if not await core.mesh.autoadd():
            raise HTTPException(400, "il firmware del gateway non ha queste impostazioni: aggiornalo")
        try:
            st = await core.mesh.set_autoadd(body.types, body.overwrite, body.max_hops)
        except RuntimeError as e:
            raise HTTPException(400, str(e))
        hops = st.get("max_hops")
        audit(u, "aggiunta automatica dei contatti",
              "tipi: " + (", ".join(st["types"]) or "nessuno")
              + (", rubrica piena: sostituisce il meno recente" if st["overwrite"] else "")
              + ("" if not hops else ", solo diretti" if hops == 1 else f", fino a {hops - 1} salti"))
        return st

    @app.post("/api/radio/reconnect")
    async def radio_reconnect(u=Depends(admin)):
        if core.firmware.busy:
            raise HTTPException(409, "aggiornamento del firmware in corso")
        if core.mesh.connecting:
            raise HTTPException(409, "riconnessione già in corso")
        audit(u, "riconnessione radio")
        asyncio.create_task(core.mesh.reconnect())
        return {"ok": True}

    # ---------- firmware MeshCore (gateway via USB, versioni dei ripetitori)
    from ..firmware import FirmwareError

    @app.get("/api/firmware")
    async def firmware_status(u=Depends(admin)):
        return await core.firmware.status()

    @app.post("/api/firmware/check")
    async def firmware_check(u=Depends(admin)):
        return await core.firmware.status(force=True)

    @app.get("/api/firmware/schedule")
    async def firmware_schedule_get(u=Depends(admin)):
        return core.firmware_schedule_settings()

    @app.put("/api/firmware/schedule")
    async def firmware_schedule_set(body: FirmwareScheduleIn, u=Depends(admin)):
        when = parse_hhmm(body.time)
        if not when:
            raise HTTPException(400, "orario non valido")
        sch = core.set_firmware_schedule(body.kind, body.enabled, body.day, when)
        audit(u, "controllo firmware " + ("gateway" if body.kind == "gateway" else "ripetitori"),
              core.firmware_schedule_text(sch[body.kind]))
        return core.firmware_schedule_settings()

    @app.put("/api/firmware/board")
    async def firmware_board(body: FirmwareIn, u=Depends(admin)):
        if core.firmware.busy:
            raise HTTPException(409, "aggiornamento del firmware in corso")
        core.firmware.set_board(body.board)
        audit(u, "scheda del gateway", body.board or "automatica")
        return await core.firmware.status()

    @app.post("/api/firmware/update")
    async def firmware_update(body: FirmwareIn, u=Depends(admin)):
        if not body.confirm:
            raise HTTPException(400, "conferma richiesta")
        try:
            st = await core.firmware.start(u["username"], body.board)
        except FirmwareError as e:
            raise HTTPException(400, str(e))
        return {"ok": True, "job": core.firmware.job, "board": st["board"], "version": st["latest"]["version"]}

    @app.post("/api/firmware/repeaters")
    async def firmware_repeaters(u=Depends(admin)):
        if core.firmware.busy:
            raise HTTPException(409, "aggiornamento del firmware in corso")
        if not core.mesh.connected:
            raise HTTPException(503, "radio gateway non collegata")
        for r in db.repeaters():
            await core.firmware.poll_repeater_version(r["name"], force=True)
        return await core.firmware.status()

    @app.post("/api/gateway/reboot")
    async def gateway_reboot(u=Depends(admin)):
        if core.firmware.busy:
            raise HTTPException(409, "aggiornamento del firmware in corso")
        audit(u, "riavvio gateway")
        await core.mesh.gateway_reboot()
        return {"ok": True}
    # ---------- advert del gateway
    @app.post("/api/advert")
    async def advert(u=Depends(admin)):
        await core.mesh.send_advert()
        audit(u, "advert gateway")
        return {"ok": True}
    @app.get("/api/cli/{node}")
    async def cli_history(node: str, u=Depends(admin)):
        return db.cli_history(node)

    @app.post("/api/cli")
    async def cli(body: CliIn, u=Depends(admin)):
        if is_dangerous(body.cmd) and not body.confirm:
            return {"ok": False, "needs_confirm": True}
        try:
            reply = await core.run_cli(body.node, body.cmd, u["username"])
        except (ValueError, RuntimeError) as e:
            raise HTTPException(400, str(e))
        return {"ok": reply is not None, "reply": reply}
