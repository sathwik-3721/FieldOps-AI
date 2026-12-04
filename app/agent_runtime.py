"""ADK runtime: one Runner + session service, and the per-turn driver behind POST /api/agent/turn.

ADK's own get_fast_api_app/api_server routes are deliberately NOT mounted: their /run endpoints are
unauthenticated and would bypass the auth/RBAC layer. Sessions are in-memory (single Cloud Run
instance); visit data itself is durable in Postgres.
"""

import asyncio
import base64
import binascii
from collections import defaultdict
from typing import Any

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import errors as genai_errors
from google.genai import types

from agents.fieldops_agent import tools as t
from agents.fieldops_agent.agent import root_agent
from app.auth import Actor
from app.db import SessionLocal
from app.errors import ServiceError
from app.models import Photo
from app.schemas import AgentTurnRequest
from app.services import photos, telemetry

APP_NAME = "fieldops"
MAX_AUDIO_BYTES = 4 * 1024 * 1024

session_service = InMemorySessionService()
runner = Runner(app_name=APP_NAME, agent=root_agent, session_service=session_service)
_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

_FRESH_VISIT_STATE = {k: None for k in t.GROUNDED_KEYS} | {t.CONFIRMED: False, t.PHOTO_ID: None}


def session_lock(actor: Actor, session_id: str) -> asyncio.Lock:
    """One turn (or one live connection) at a time per conversation."""
    return _locks[f"{actor.id}:{session_id}"]


def photo_delta(actor: Actor, visit_id: str, photo_id: str) -> dict[str, Any]:
    """Validate a newly attached photo; it voids any earlier verdict and read-back."""
    with SessionLocal.begin() as s:
        photos.ensure_visit(s, actor, visit_id)
        photo = s.get(Photo, photo_id)
        if photo is None or photo.visit_id != visit_id:
            raise ServiceError(404, "photo_not_found", "Photo not found for this visit")
    return {t.PHOTO_ID: photo_id, t.VERIFICATION: None, t.PROPOSAL: None,
            t.PROPOSAL_INVOCATION: None, t.CONFIRMED: False}


async def prepare_session(actor: Actor, req: AgentTurnRequest) -> dict[str, Any]:
    """Create the session if needed and return the server-owned state changes for this turn."""
    return await _state_delta(actor, req)


async def _state_delta(actor: Actor, req: AgentTurnRequest) -> dict[str, Any]:
    """Server-owned state for this turn: identity, visit, photo, UI confirmation."""
    session = await session_service.get_session(app_name=APP_NAME, user_id=actor.id, session_id=req.session_id)
    if session is None:
        await session_service.create_session(
            app_name=APP_NAME,
            user_id=actor.id,
            session_id=req.session_id,
            state={t.USER_ID: actor.id, t.USER_ROLE: actor.role, t.VISIT_ID: req.visit_id, **_FRESH_VISIT_STATE},
        )
        state: dict[str, Any] = {t.VISIT_ID: req.visit_id}
    else:
        state = dict(session.state)

    delta: dict[str, Any] = {}
    if state.get(t.VISIT_ID) != req.visit_id:  # new visit in the same conversation: drop grounded facts
        delta |= {t.VISIT_ID: req.visit_id, **_FRESH_VISIT_STATE}
        state = {**state, **delta}

    if req.photo_id and req.photo_id != state.get(t.PHOTO_ID):
        delta |= photo_delta(actor, req.visit_id, req.photo_id)

    if req.confirm:
        if not state.get(t.PROPOSAL) and not delta.get(t.PROPOSAL):
            raise ServiceError(409, "nothing_to_confirm", "There is no read-back awaiting confirmation")
        delta[t.CONFIRMED] = True
    return delta


def _user_content(req: AgentTurnRequest) -> types.Content:
    parts: list[types.Part] = []
    if req.audio_base64:
        if not req.audio_mime_type:
            raise ServiceError(422, "missing_audio_mime_type", "audio_mime_type is required with audio")
        try:
            audio = base64.b64decode(req.audio_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ServiceError(422, "invalid_audio", "audio_base64 is not valid base64") from exc
        if len(audio) > MAX_AUDIO_BYTES:
            raise ServiceError(413, "audio_too_large", "Audio clip exceeds 4 MB")
        parts.append(types.Part.from_bytes(data=audio, mime_type=req.audio_mime_type))

    text = req.message
    if not text and req.confirm:
        text = "Yes, that's correct. Submit it."
    if not text and req.photo_id and not parts:
        text = "I attached a photo of the fault."
    if text:
        parts.append(types.Part(text=text))
    if not parts:
        raise ServiceError(422, "empty_turn", "Provide a message, audio, photo or confirmation")
    return types.Content(role="user", parts=parts)


def add_usage(usage: dict[str, int], um: types.GenerateContentResponseUsageMetadata) -> None:
    audio = sum(
        d.token_count or 0 for d in (um.prompt_tokens_details or []) if d.modality == types.MediaModality.AUDIO
    )
    usage["audio"] += audio
    usage["text_image"] += max((um.prompt_token_count or 0) - audio, 0)
    usage["output"] += (um.candidates_token_count or 0) + (um.thoughts_token_count or 0)


def summarize(obj: Any, limit: int = 600) -> Any:
    """Compact tool payloads for the UI's tool pills."""
    text = str(obj)
    return obj if len(text) <= limit else text[:limit] + "…"


def state_view(state: dict[str, Any]) -> dict[str, Any]:
    proposal, result = state.get(t.PROPOSAL), state.get(t.VISIT_RESULT)
    return {
        "visit_id": state.get(t.VISIT_ID),
        "photo_id": state.get(t.PHOTO_ID),
        "resolved": state.get(t.RESOLVED),
        "inventory": state.get(t.INVENTORY),
        "verification": state.get(t.VERIFICATION),
        "proposal": proposal,
        "awaiting_confirmation": bool(proposal) and not result,
        "visit_result": result,
    }


async def run_turn(actor: Actor, req: AgentTurnRequest) -> dict[str, Any]:
    async with session_lock(actor, req.session_id):
        delta = await _state_delta(actor, req)
        content = _user_content(req)

        replies: list[str] = []
        tool_events: list[dict[str, Any]] = []
        usage = {"audio": 0, "text_image": 0, "output": 0}
        try:
            async for event in runner.run_async(
                user_id=actor.id, session_id=req.session_id, new_message=content, state_delta=delta or None
            ):
                for call in event.get_function_calls():
                    tool_events.append({"type": "call", "name": call.name, "args": dict(call.args or {})})
                for resp in event.get_function_responses():
                    tool_events.append({"type": "result", "name": resp.name, "result": summarize(resp.response)})
                if event.content and event.author == root_agent.name and not event.partial:
                    replies += [p.text for p in event.content.parts or [] if p.text and not p.thought]
                if event.usage_metadata and not event.partial:
                    add_usage(usage, event.usage_metadata)
        except genai_errors.APIError as exc:
            raise ServiceError(502, "gemini_unavailable", f"Gemini request failed: {exc.message or exc}") from exc

        with SessionLocal.begin() as s:
            telemetry.record_usage(
                s, req.session_id,
                audio_tokens=usage["audio"], text_image_tokens=usage["text_image"], output_tokens=usage["output"],
            )

        session = await session_service.get_session(app_name=APP_NAME, user_id=actor.id, session_id=req.session_id)
        return {
            "session_id": req.session_id,
            "reply": " ".join(r.strip() for r in replies if r.strip()),
            "tool_events": tool_events,
            "state": state_view(dict(session.state) if session else {}),
            "usage": usage,
        }
