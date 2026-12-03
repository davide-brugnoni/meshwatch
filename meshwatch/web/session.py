"""Sessione (login, primo accesso), stato della pagina e tempo reale."""
import asyncio
import time

from fastapi import Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from ..auth import hash_password
from .common import COOKIE
from .models import LoginIn, SetupIn


def register(app, c):
    """Rotte di quest'area. c: contesto comune creato da create_app (vedi common.Ctx)."""
    core, db, auth, tiles, public, public_map, client_ip, resolve_user, current_user = c.core, c.db, c.auth, c.tiles, c.public, c.public_map, c.client_ip, c.resolve_user, c.current_user

    # ---------- sessione
    @app.post("/api/login")
    async def login(body: LoginIn, req: Request, resp: Response):
        ip = client_ip(req)
        if auth.blocked(ip):
            raise HTTPException(429, "troppi tentativi errati: riprova tra 15 minuti")
        token = auth.login(body.username, body.password, ip)
        if not token:
            core.audit(body.username[:32], "login fallito", "", ip)
            if auth.blocked(ip):
                core.audit(body.username[:32], "IP bloccato per 15 minuti", "troppi tentativi errati", ip)
            raise HTTPException(401, "credenziali errate")
        core.audit(body.username, "login", "", ip)
        resp.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                        secure=public, max_age=30 * 86400)
        return {"ok": True}

    @app.post("/api/logout")
    async def logout(resp: Response):
        resp.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    async def me(req: Request):
        u = resolve_user(req) or {"username": None, "role": None}
        return {**u, "auth": auth.enabled, "setup": not auth.enabled and not public,
                "public_map": public_map, "tile_cache": tiles.enabled()}

    # Primo avvio: crea l'utente admin. Possibile solo finché non esistono utenti
    # e mai in modalità public (lì il programma non parte senza utenti).
    @app.post("/api/setup")
    async def setup(body: SetupIn, req: Request, resp: Response):
        if public or auth.enabled:
            raise HTTPException(403, "password admin già impostata")
        db.set_user(body.username, hash_password(body.password), "admin")
        core.audit(body.username, "password admin impostata (primo accesso)", "", client_ip(req))
        resp.set_cookie(COOKIE, auth.login(body.username, body.password, client_ip(req)),
                        httponly=True, samesite="strict", secure=public, max_age=30 * 86400)
        return {"ok": True}

    # ---------- stato
    @app.get("/api/state")
    async def state(hours: int = 24, until: int | None = None, u=Depends(current_user)):
        # until: fine di un intervallo personalizzato (al massimo 31 giorni, mai nel futuro)
        if until is not None:
            until = min(until, int(time.time()))
        # le query girano in un thread: intanto il server continua a servire tessere e script
        s = await asyncio.to_thread(core.state, max(1, min(hours, 24 * 31)),
                                    core.mesh.contacts(), core.gateway_node(), until)
        if u["role"] == "guest":
            s["contacts"] = []   # l'ospite vede la mappa, non la rubrica della radio
            for t in s["trackers"]:
                t["route"] = None   # né i ripetitori attraversati
                for p in t["track"]:
                    p.pop("via", None)
        else:
            s["unread"] = await asyncio.to_thread(db.unread_count)
        return s

    # ---------- aggiornamenti in tempo reale (Server-Sent Events)
    @app.get("/api/events")
    async def events(req: Request, u=Depends(current_user)):
        try:
            sub = core.events.subscribe()
        except (OverflowError, RuntimeError) as e:
            raise HTTPException(503, str(e))
        allowed = {"state"} if u["role"] == "guest" else {"state", "chat"}
        return StreamingResponse(core.events.stream(sub, allowed, req.is_disconnected), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
