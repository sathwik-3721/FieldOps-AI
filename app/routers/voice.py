"""WS /ws/voice/{session_id}: hands-free Gemini Live voice for technicians."""

import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.auth import get_actor
from app.errors import ServiceError
from app.live_bridge import LiveSession

router = APIRouter(tags=["voice"])


@router.websocket("/ws/voice/{session_id}")
async def voice(ws: WebSocket, session_id: str, visit_id: str = "", user_id: str = "", role: str = ""):
    """Browsers can't set headers on a WebSocket, so the demo identity comes in the query string and is
    checked against the users table exactly like the X-User-* headers."""
    try:
        actor = get_actor(user_id or None, role or None)
        if actor.role != "technician":
            raise ServiceError(403, "forbidden", "Only technicians can start a voice session")
        if not (8 <= len(session_id) <= 64 and 8 <= len(visit_id) <= 64):
            raise ServiceError(422, "invalid_ids", "session_id and visit_id must be 8-64 characters")
    except ServiceError as exc:
        await ws.close(code=4000 + exc.status_code, reason=exc.detail[:120])
        return
    await ws.accept()
    await LiveSession(ws, actor, session_id, visit_id).run()
    with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already closed by the browser
        await ws.close()
