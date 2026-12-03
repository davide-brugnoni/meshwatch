"""Dispositivi seguiti: richieste di posizione, modifica, tracce e soglie dei sensori."""
import time

from fastapi import Depends, HTTPException

from ..core import fmt_sensor, sensor_info
from .common import HOURS_RE
from .models import TrackerIn, SensorRuleIn


def register(app, c):
    """Rotte di quest'area. c: contesto comune creato da create_app (vedi common.Ctx)."""
    core, db, audit, viewer, admin, get_tracker = c.core, c.db, c.audit, c.viewer, c.admin, c.get_tracker

    # ---------- tracker
    @app.post("/api/trackers/{tid}/poll")
    async def poll_tracker(tid: int, u=Depends(viewer)):
        get_tracker(tid)
        res = await core.poll_tracker(tid)
        return {"ok": res is not None, "result": res}

    @app.post("/api/trackers")
    async def add_tracker(body: TrackerIn, u=Depends(admin)):
        if not body.contact:
            raise HTTPException(400, "scegli il contatto MeshCore")
        if body.active_hours and not HOURS_RE.match(body.active_hours):
            raise HTTPException(400, "fascia oraria nel formato 06:00-20:00")
        f = {k: v for k, v in body.model_dump().items() if v is not None}
        f["label"] = f.get("label") or body.contact
        f["paused"] = 1 if f.get("paused") else 0
        tid = db.add_tracker(**f)
        core.schedule_now(tid)
        audit(u, "dispositivo aggiunto", f["label"])
        core.events.publish("state")
        return {"ok": True, "id": tid}

    @app.put("/api/trackers/{tid}")
    async def edit_tracker(tid: int, body: TrackerIn, u=Depends(admin)):
        old = get_tracker(tid)
        if body.active_hours and not HOURS_RE.match(body.active_hours):
            raise HTTPException(400, "fascia oraria nel formato 06:00-20:00")
        f = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k == "active_hours"}
        if "active_hours" in f and f["active_hours"] is None:
            f["active_hours"] = ""
        if "paused" in f:
            f["paused"] = 1 if f["paused"] else 0
        db.update_tracker(tid, **f)
        audit(u, "dispositivo modificato", old["label"] + ": " + ", ".join(f"{k}={v}" for k, v in f.items()))
        if "paused" in f and old["paused"] and not f["paused"]:
            core.schedule_now(tid)                 # ripreso: chiede subito
        elif "interval_min" in f or "moving_interval_min" in f:
            core.next_due[tid] = time.time() + core.interval_min(db.tracker(tid)) * 60
        core.events.publish("state")
        return {"ok": True}

    @app.delete("/api/trackers/{tid}")
    async def delete_tracker(tid: int, u=Depends(admin)):
        audit(u, "dispositivo eliminato", get_tracker(tid)["label"])
        db.delete_tracker(tid)
        core.next_due.pop(tid, None)
        core.events.publish("state")
        return {"ok": True}

    @app.delete("/api/trackers/{tid}/track")
    async def clear_tracker_track(tid: int, keep_last: bool = False, u=Depends(admin)):
        t = get_tracker(tid)
        n = db.clear_track(tid, keep_last)
        audit(u, "traccia cancellata", f"{t['label']}: {n} punti")
        core.events.publish("state")
        return {"ok": True, "deleted": n}

    @app.delete("/api/track")
    async def clear_all_tracks(keep_last: bool = False, u=Depends(admin)):
        n = db.clear_track(None, keep_last)
        audit(u, "tracce cancellate", f"tutti i dispositivi: {n} punti")
        core.events.publish("state")
        return {"ok": True, "deleted": n}

    # ---------- soglie dei sensori
    @app.get("/api/trackers/{tid}/rules")
    async def sensor_rules(tid: int, u=Depends(admin)):
        get_tracker(tid)
        rules = [{**r, **sensor_info(r["type"], r["channel"])} for r in db.sensor_rules(tid)]
        sensors = [{"type": x["type"], "channel": x["channel"], **sensor_info(x["type"], x["channel"])}
                   for x in db.sensor_latest(tid)]
        return {"rules": rules, "sensors": sensors}

    @app.post("/api/trackers/{tid}/rules")
    async def add_sensor_rule(tid: int, body: SensorRuleIn, u=Depends(admin)):
        t = get_tracker(tid)
        if len(db.sensor_rules(tid)) >= 20:
            raise HTTPException(400, "massimo 20 soglie per dispositivo")
        rid = db.add_sensor_rule(tid, body.type, body.channel, body.op, body.value)
        audit(u, "soglia sensore aggiunta", f"{t['label']}: {sensor_info(body.type, body.channel)['label']} "
              f"{body.op} {fmt_sensor(body.type, body.channel, body.value)}")
        return {"ok": True, "id": rid}

    @app.delete("/api/trackers/{tid}/rules/{rid}")
    async def delete_sensor_rule(tid: int, rid: int, u=Depends(admin)):
        t = get_tracker(tid)
        if not any(r["id"] == rid for r in db.sensor_rules(tid)):
            raise HTTPException(404, "soglia non trovata")
        db.delete_sensor_rule(rid)
        core.alerts.get(("t", tid), set()).discard(f"rule{rid}")
        audit(u, "soglia sensore rimossa", t["label"])
        return {"ok": True}
