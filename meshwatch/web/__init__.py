"""Pagina web e API di MeshWatch (FastAPI).

create_app() prepara quello che serve a tutte le rotte (utente collegato, ruoli, registro
delle attività) e poi fa registrare le rotte a un modulo per area:
session (login, stato, tempo reale), chat, network (rete, ripetitori, gateway, rubrica,
firmware, terminale), trackers (dispositivi e sensori), manage (utenti, sistema, backup,
ripristino, aggiornamenti, Telegram, cache delle mappe). I dati in ingresso sono in models.
"""
from types import SimpleNamespace

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from ..tiles import TileCache
from .common import WEB_DIR, COOKIE, GUEST, ROLES

from . import chat, manage, network, session, trackers

__all__ = ["create_app"]


class Compress:
    """Comprime pagina, script, stile e risposte JSON (leaflet.js: 148 KB → 43 KB sul WiFi del Raspberry).
    Restano fuori il tempo reale (va spedito subito, non accumulato), le tessere (PNG/JPEG
    già compressi) e il backup."""
    SKIP = ("/api/events", "/api/tiles/", "/api/backup")

    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1000, compresslevel=5)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not scope["path"].startswith(self.SKIP):
            return await self.gzip(scope, receive, send)
        return await self.app(scope, receive, send)


def create_app(core, auth, web_cfg, updater=None, tiles=None):
    public = web_cfg.get("mode", "lan") == "public"
    # mappa visibile senza login (sola lettura): di default sì in casa, no su Internet
    public_map = bool(web_cfg.get("public_map", not public))
    db = core.db
    tiles = tiles or TileCache(db)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Compress)

    def client_ip(req: Request):
        if public:   # dietro Cloudflare Tunnel / reverse proxy
            ip = req.headers.get("cf-connecting-ip") or req.headers.get("x-forwarded-for", "")
            if ip:
                return ip.split(",")[0].strip()
        return req.client.host if req.client else "?"

    def resolve_user(req: Request):
        """Utente collegato, ospite (se la mappa è libera) o None."""
        return auth.user_from_token(req.cookies.get(COOKIE)) or (GUEST if public_map else None)

    def current_user(req: Request):
        u = resolve_user(req)
        if not u:
            raise HTTPException(401, "login richiesto")
        return {**u, "ip": client_ip(req)}

    def audit(u, action, detail=""):
        core.audit(u["username"], action, detail, u.get("ip", ""))

    def needs(role):
        def dep(u=Depends(current_user)):
            if ROLES.get(u["role"], -1) < ROLES[role]:
                # l'ospite viene mandato al login, un viewer ha già fatto il login
                if u["role"] == "guest":
                    raise HTTPException(401, "login richiesto")
                raise HTTPException(403, "solo amministratore")
            return u
        return dep

    viewer = needs("viewer")
    admin = needs("admin")

    def get_tracker(tid):
        t = db.tracker(tid)
        if not t:
            raise HTTPException(404, "dispositivo non trovato")
        return t

    @app.middleware("http")
    async def headers(req, call_next):
        resp = await call_next(req)
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if req.url.path.startswith("/api/") and "cache-control" not in resp.headers:   # le tessere hanno la loro
            resp.headers["Cache-Control"] = "no-store"
        elif req.url.path == "/" or req.url.path.startswith("/assets/"):
            # dopo un aggiornamento il browser deve prendere subito pagina, stile e script nuovi
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.get("/")
    async def index():
        return FileResponse(WEB_DIR / "index.html")

    # Per il watchdog di systemd (meshwatch/watchdog.py): risponde se il server è vivo.
    # Non tocca database né radio, così una pulizia lunga del database non fa scattare il riavvio.
    @app.get("/api/health")
    async def health():
        return {"ok": True}

    c = SimpleNamespace(core=core, db=db, auth=auth, tiles=tiles, updater=updater, public=public, public_map=public_map,
                        web_cfg=web_cfg, client_ip=client_ip, resolve_user=resolve_user, current_user=current_user,
                        audit=audit, needs=needs, viewer=viewer, admin=admin, get_tracker=get_tracker)
    for area in (session, chat, network, trackers, manage):
        area.register(app, c)

    app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")
    app.mount("/vendor", StaticFiles(directory=WEB_DIR / "vendor"), name="vendor")
    return app
