"""Gestione: utenti, dashboard pubblica, sistema, aggiornamenti, manutenzione e backup,
ripristino, riepilogo Telegram, avvisi batteria, cache delle mappe, registro attività."""
import asyncio
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path

from fastapi import Depends, HTTPException, Request, Response

from ..auth import hash_password
from .. import maintenance, restore, system
from ..tiles import TileError
from ..core import parse_hhmm
from ..updater import UpdateError
from .common import HOURS_RE
from .models import (
    PublishIn,
    MaintenanceIn,
    RestoreIn,
    ReportIn,
    BatteryAlertsIn,
    TileCacheIn,
    UserIn,
)


WEEKDAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


def register(app, c):
    """Rotte di quest'area. c: contesto comune creato da create_app (vedi common.Ctx)."""
    core, db, tiles, updater, current_user, audit, admin = c.core, c.db, c.tiles, c.updater, c.current_user, c.audit, c.admin

    # ---------- amministrazione
    @app.get("/api/admin")
    async def admin_data(u=Depends(admin)):
        return {
            "trackers": db.trackers(),
            "repeaters": [{"name": r["name"], "has_password": bool(r["password"])} for r in db.repeaters()],
            "users": db.users(),
            "contacts": core.mesh.contacts(),
            "me": u["username"],
        }

    @app.post("/api/users")
    async def add_user(body: UserIn, u=Depends(admin)):
        if not body.username or not body.password:
            raise HTTPException(400, "utente e password (almeno 6 caratteri) obbligatori")
        if db.user(body.username):
            raise HTTPException(400, "utente già esistente")
        role = body.role or "viewer"
        if not db.users() and role != "admin":
            raise HTTPException(400, "il primo utente deve essere admin")
        db.set_user(body.username, hash_password(body.password), role)
        audit(u, "utente creato", f"{body.username} ({role})")
        return {"ok": True, "first": len(db.users()) == 1}

    @app.put("/api/users/{username}")
    async def edit_user(username: str, body: UserIn, u=Depends(admin)):
        target = db.user(username)
        if not target:
            raise HTTPException(404, "utente non trovato")
        admins = [x for x in db.users() if x["role"] == "admin"]
        if body.role == "viewer" and target["role"] == "admin" and len(admins) <= 1:
            raise HTTPException(400, "deve restare almeno un admin")
        db.set_user(username, hash_password(body.password) if body.password else None, body.role)
        audit(u, "utente modificato", username + (" (nuova password)" if body.password else "")
              + (f" (ruolo {body.role})" if body.role else ""))
        return {"ok": True}

    @app.delete("/api/users/{username}")
    async def delete_user(username: str, u=Depends(admin)):
        target = db.user(username)
        if not target:
            raise HTTPException(404, "utente non trovato")
        admins = [x for x in db.users() if x["role"] == "admin"]
        if target["role"] == "admin" and len(admins) <= 1:
            raise HTTPException(400, "deve restare almeno un admin")
        db.delete_user(username)
        audit(u, "utente eliminato", username)
        return {"ok": True}
    # ---------- dashboard pubblica (Gestione → Dashboard)
    def publish_info():
        from ..publish import GRIDS, SECTIONS
        st = core.publisher.settings()
        return {**{k: st[k] for k in ("url", "interval_min", "grid_m", "companions", "title", "sections")},
                "enabled": st["on"], "ready": st["enabled"], "token_set": bool(st["token"]),
                "last": core.publisher.last, "all_sections": SECTIONS, "grids": GRIDS}

    @app.get("/api/publish")
    async def publish_get(u=Depends(admin)):
        return publish_info()

    @app.put("/api/publish")
    async def publish_set(body: PublishIn, u=Depends(admin)):
        from ..publish import GRIDS, SECTIONS, save_settings
        new = body.model_dump(exclude_none=True)
        if "sections" in new:
            new["sections"] = [x for x in new["sections"] if x in SECTIONS]
        if "grid_m" in new and new["grid_m"] not in GRIDS:
            raise HTTPException(422, "precisione delle posizioni non valida")
        if "title" in new:
            new["title"] = new["title"].strip()
        st = save_settings(db, core.cfg, **new)
        core.publisher.wake.set()
        audit(u, "dashboard pubblica", (f"attiva, ogni {st['interval_min']} min verso {st['url']}" if st["enabled"]
                                         else "spenta" if not st["on"] else "incompleta (manca indirizzo o token)")
              + (" · token cambiato" if body.token or body.clear_token else ""))
        return publish_info()

    @app.post("/api/publish/send")
    async def publish_send(u=Depends(admin)):
        try:
            await core.publisher.send_once()
        except Exception as e:
            core.publisher.last = {"ok": False, "ts": int(time.time()), "error": str(e)[:200], "bytes": None}
            raise HTTPException(502, str(e)[:200])
        audit(u, "dashboard pubblica", "invio manuale")
        return publish_info()

    @app.get("/api/publish/preview")
    async def publish_preview(u=Depends(admin)):
        return await core.publisher.data()
    # ---------- sistema (Raspberry)
    @app.get("/api/system")
    async def system_info(u=Depends(admin)):
        return {**system.info(),
                "can_reboot": await system.can_sudo("reboot"),
                "can_poweroff": await system.can_sudo("poweroff")}

    @app.post("/api/system/{action}")
    async def system_action(action: str, u=Depends(admin)):
        if action not in ("reboot", "poweroff"):
            raise HTTPException(404, "azione sconosciuta")
        if not await system.can_sudo(action):
            raise HTTPException(403, "permesso mancante: esegui una volta il comando indicato nel README")
        audit(u, "riavvio Raspberry" if action == "reboot" else "spegnimento Raspberry")
        asyncio.create_task(system.run_later(action))
        return {"ok": True}

    # ---------- aggiornamento del programma
    def get_updater():
        if updater is None:
            raise HTTPException(503, "aggiornamento non disponibile")
        return updater

    @app.get("/api/update")
    async def update_status(u=Depends(admin)):
        return get_updater().status()

    @app.post("/api/update/check")
    async def update_check(u=Depends(admin)):
        try:
            return await get_updater().check()
        except UpdateError as e:
            raise HTTPException(502, str(e))

    @app.post("/api/update/apply")
    async def update_apply(u=Depends(admin)):
        try:
            await get_updater().start()
        except UpdateError as e:
            raise HTTPException(400, str(e))
        audit(u, "aggiornamento avviato")
        return {"ok": True}

    # ---------- manutenzione e backup
    @app.get("/api/maintenance")
    async def maintenance_info(u=Depends(admin)):
        return {**maintenance.settings(db), **maintenance.db_info(db),
                "telegram": bool(core.file_senders), "backup_crypto": maintenance.crypto_available()}

    @app.put("/api/maintenance")
    async def maintenance_set(body: MaintenanceIn, u=Depends(admin)):
        if body.retention_days is not None:
            if 0 < body.retention_days < 7:
                raise HTTPException(400, "tieni almeno 7 giorni di dati (0 = per sempre)")
            db.set("retention_days", body.retention_days)
        if body.backup_telegram is not None:
            if body.backup_telegram and not core.file_senders:
                raise HTTPException(400, "Telegram non è configurato")
            db.set("backup_telegram", "1" if body.backup_telegram else "0")
        if body.backup_kind is not None:
            db.set("backup_kind", body.backup_kind)
        if body.backup_password is not None:
            try:
                maintenance.set_backup_password(db, body.backup_password)
            except maintenance.BackupError as e:
                raise HTTPException(400, str(e))
            audit(u, "password del backup " + ("impostata" if body.backup_password else "rimossa"))
            if body.retention_days is None and body.backup_telegram is None and body.backup_kind is None:
                return {"ok": True}
        st = maintenance.settings(db)
        audit(u, "impostazioni manutenzione", f"conserva {st['retention_days'] or 'per sempre'} giorni, "
              f"backup Telegram {('sì, ' + st['backup_kind']) if st['backup_telegram'] else 'no'}")
        return {"ok": True}

    # ---------- ripristino di un backup
    def restart_soon():
        """Riavvio come dopo un aggiornamento: __main__ chiude tutto e systemd fa ripartire il servizio,
        che all'avvio mette al loro posto i file del ripristino (restore.apply_pending)."""
        from ..updater import restart_event
        asyncio.get_running_loop().call_later(1.5, restart_event.set)

    @app.get("/api/restore")
    async def restore_info(u=Depends(admin)):
        return restore.status(core.cfg)

    @app.post("/api/restore/check")
    async def restore_check(req: Request, u=Depends(admin)):
        import base64
        try:
            pw = base64.b64decode(req.headers.get("x-backup-password", "")).decode("utf-8")
        except ValueError:
            raise HTTPException(400, "password non leggibile")
        root = restore.base_dir(core.cfg)
        root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".zip", dir=root)
        size = 0
        try:
            with os.fdopen(fd, "wb") as f:
                async for chunk in req.stream():   # su disco, non in memoria: il database può essere grande
                    size += len(chunk)
                    if size > restore.MAX_UPLOAD:
                        raise HTTPException(413, "file troppo grande")
                    f.write(chunk)
            if not size:
                raise HTTPException(400, "nessun file caricato")
            try:
                out = await asyncio.to_thread(restore.check, tmp, pw, db, core.cfg)
            except restore.RestoreError as e:
                if e.code == "password":
                    raise HTTPException(422, {"code": "password", "message": str(e)})
                raise HTTPException(400, str(e))
        finally:
            Path(tmp).unlink(missing_ok=True)
        audit(u, "backup caricato per il ripristino",
              datetime.fromtimestamp(out["backup_ts"]).strftime("del %d/%m/%Y %H:%M") if out.get("backup_ts") else "")
        return out

    @app.post("/api/restore/apply")
    async def restore_apply(body: RestoreIn, u=Depends(admin)):
        try:
            r = await asyncio.to_thread(restore.apply, body.token, body.data, body.config, db, core.cfg, u["username"],
                                        body.settings)
        except restore.RestoreError as e:
            raise HTTPException(400, str(e))
        what = [x for x, on in (("dati", body.data), ("impostazioni della pagina", r.get("settings")),
                                ("file di configurazione", body.config)) if on]
        audit(u, "ripristino del backup avviato", ", ".join(what) + ": riavvio")
        restart_soon()
        return r

    @app.post("/api/restore/undo")
    async def restore_undo(u=Depends(admin)):
        try:
            r = await asyncio.to_thread(restore.undo, db, core.cfg, u["username"])
        except restore.RestoreError as e:
            raise HTTPException(400, str(e))
        audit(u, "ripristino annullato", "rimesso lo stato precedente: riavvio")
        restart_soon()
        return r

    # ---------- riepilogo giornaliero su Telegram
    @app.get("/api/telegram/report")
    async def report_get(u=Depends(admin)):
        return core.report_settings()

    @app.put("/api/telegram/report")
    async def report_set(body: ReportIn, u=Depends(admin)):
        when = parse_hhmm(body.time)
        if not when:
            raise HTTPException(400, "orario non valido")
        if body.enabled and not core.reporters:
            raise HTTPException(400, "Telegram non è configurato")
        if body.enabled:
            core.set_report_time(when)
        else:
            core.db.set("tg_report_prev", when)
            core.set_report_time("")
        audit(u, "riepilogo automatico", f"ogni giorno alle {when}" if body.enabled else "disattivato")
        if body.weekly is not None or body.weekly_day is not None or body.weekly_time:
            wt = parse_hhmm(body.weekly_time) if body.weekly_time else None
            if body.weekly_time and not wt:
                raise HTTPException(400, "orario non valido")
            if body.weekly and not core.reporters:
                raise HTTPException(400, "Telegram non è configurato")
            w = core.set_weekly(body.weekly, body.weekly_day, wt)
            audit(u, "riepilogo settimanale", f"{WEEKDAYS[w['weekly_day']]} alle {w['weekly_time']}" if w["weekly"] else "disattivato")
        return core.report_settings()

    @app.post("/api/telegram/report/send")
    async def report_send(kind: str = "day", u=Depends(admin)):
        if not core.reporters:
            raise HTTPException(400, "Telegram non è configurato")
        if kind not in ("day", "week"):
            raise HTTPException(400, "tipo di riepilogo non valido")
        for send in core.reporters:
            await send(kind)
        audit(u, "riepilogo settimanale inviato su Telegram" if kind == "week" else "riepilogo inviato su Telegram")
        return {"ok": True}

    @app.post("/api/maintenance/purge")
    async def maintenance_purge(u=Depends(admin)):
        if not maintenance.settings(db)["retention_days"]:
            raise HTTPException(400, "conservazione impostata a \"per sempre\": niente da pulire")
        return {"ok": True, "deleted": await core.run_purge(u["username"])}

    @app.get("/api/backup")
    async def backup_download(kind: str = "completo", u=Depends(admin)):
        if kind not in maintenance.KINDS:
            raise HTTPException(400, "tipo di backup sconosciuto")
        try:
            data, name = await asyncio.to_thread(maintenance.make_backup, db, core.cfg.get("_config_path"), kind)
        except maintenance.BackupError as e:
            raise HTTPException(503, str(e))
        audit(u, "backup scaricato", name + (" (protetto da password)" if maintenance.settings(db)["backup_protected"] else ""))
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/backup/telegram")
    async def backup_telegram(kind: str | None = None, u=Depends(admin)):
        if kind is not None and kind not in maintenance.KINDS:
            raise HTTPException(400, "tipo di backup sconosciuto")
        try:
            if not await core.send_backup(u["username"], kind):
                raise HTTPException(400, "Telegram non è configurato")
        except maintenance.BackupError as e:
            raise HTTPException(503, str(e))
        return {"ok": True}

    # ---------- avvisi batteria bassa
    @app.get("/api/alerts/battery")
    async def battery_alerts_info(u=Depends(admin)):
        return core.battery_alert_settings()

    @app.put("/api/alerts/battery")
    async def battery_alerts_set(body: BatteryAlertsIn, u=Depends(admin)):
        if body.batt_quiet is not None:
            q = body.batt_quiet.strip()
            if not HOURS_RE.match(q) or (q and q[:5] == q[6:]):
                raise HTTPException(400, "fascia di silenzio non valida (es. 22:00-07:00)")
            db.set("batt_quiet", q)
        if body.batt_repeat_h is not None:
            db.set("batt_repeat_h", body.batt_repeat_h)
        st = core.battery_alert_settings()
        audit(u, "avvisi batteria", (f"ripeti ogni {st['batt_repeat_h']} ore" if st["batt_repeat_h"] else "una volta sola")
              + (f", silenzio {st['batt_quiet']}" if st["batt_quiet"] else ""))
        return {"ok": True}

    # ---------- cache delle mappe
    # chi vede la mappa può chiedere le tessere: il Raspberry le scarica solo per chi ha accesso
    @app.get("/api/tiles/{layer}/{z}/{x}/{y}")
    async def tile(layer: str, z: int, x: int, y: int, u=Depends(current_user)):
        try:
            data, ctype, ttl = await tiles.get(layer, z, x, y)
        except TileError as e:
            raise HTTPException(e.status, str(e))
        return Response(data, media_type=ctype,
                        headers={"Cache-Control": f"private, max-age={max(60, min(ttl, 7 * 86400))}"})

    @app.get("/api/tilecache")
    async def tilecache_info(u=Depends(admin)):
        import shutil
        info = tiles.info()
        info["disk_free"] = shutil.disk_usage(Path(tiles.path).resolve().parent).free
        return info

    @app.put("/api/tilecache")
    async def tilecache_set(body: TileCacheIn, u=Depends(admin)):
        if body.enabled is not None:
            db.set("tile_cache", "1" if body.enabled else "0")
        if body.max_mb is not None:
            await asyncio.to_thread(tiles.set_limit, body.max_mb)
        i = tiles.info()
        audit(u, "cache delle mappe", f"{'attiva' if i['enabled'] else 'disattivata'}, massimo {i['max_mb']} MB")
        return {"ok": True}

    @app.post("/api/tilecache/clear")
    async def tilecache_clear(u=Depends(admin)):
        n = await asyncio.to_thread(tiles.clear)
        audit(u, "cache delle mappe svuotata", f"{n} tessere")
        return {"ok": True, "deleted": n}
    @app.get("/api/audit")
    async def audit_log(u=Depends(admin)):
        return db.audit(300)
