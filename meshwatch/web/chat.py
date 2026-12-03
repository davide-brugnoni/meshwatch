"""Chat dalla radio del gateway."""
import time

from fastapi import Depends, HTTPException

from .models import ChatIn, ChatReadIn


def register(app, c):
    """Rotte di quest'area. c: contesto comune creato da create_app (vedi common.Ctx)."""
    core, db, audit, viewer, admin = c.core, c.db, c.audit, c.viewer, c.admin

    # ---------- chat (solo utenti con login: admin e viewer)
    @app.get("/api/chat")
    async def chat_list(u=Depends(viewer)):
        return {"conversations": db.conversations(), "targets": core.chat_targets(),
                "unread": db.unread_count(), "radio_connected": core.mesh.connected,
                "limits": {"dm": core.max_text_bytes("dm"), "chan": core.max_text_bytes("chan")},
                "last_id": (db._one("SELECT MAX(id) AS n FROM messages") or {}).get("n") or 0}

    @app.get("/api/chat/messages")
    async def chat_messages(kind: str, peer: str, before: int | None = None, u=Depends(viewer)):
        return db.messages(kind, peer, before)

    @app.get("/api/chat/updates")
    async def chat_updates(after: int = 0, u=Depends(viewer)):
        """Messaggi nuovi e cambi di stato degli invii recenti."""
        new = db.messages_after(after)
        recent = db._all("SELECT id, status, attempts, trip_ms FROM messages WHERE dir='out' AND ts>? ",
                         (int(time.time()) - 600,))
        return {"messages": new, "status": recent, "unread": db.unread_count()}

    @app.post("/api/chat")
    async def chat_send(body: ChatIn, u=Depends(viewer)):
        try:
            mid = core.send_chat(body.kind, body.peer, body.text, u["username"])
        except OverflowError as e:
            raise HTTPException(429, str(e))
        except RuntimeError as e:
            raise HTTPException(503, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True, "message": db.message(mid)}

    @app.post("/api/chat/read")
    async def chat_read(body: ChatReadIn, u=Depends(viewer)):
        db.mark_read(body.kind, body.peer)
        return {"ok": True}

    @app.delete("/api/chat")
    async def chat_delete(kind: str, peer: str, u=Depends(admin)):
        n = db.delete_conversation(kind, peer)
        audit(u, "conversazione cancellata", f"{kind} {peer}: {n} messaggi")
        return {"ok": True, "deleted": n}
