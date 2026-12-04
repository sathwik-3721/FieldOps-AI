"""Gemini Live bridge: WS /ws/voice/{session_id} <-> ADK runner.run_live.

Wire protocol (browser <-> server):
  client -> server  binary: 16 kHz mono PCM16 mic audio
                    text:   {"type": "photo", "photo_id"} | {"type": "confirm"} | {"type": "text", "text"}
                            | {"type": "stop"}
  server -> client  binary: 24 kHz mono PCM16 agent speech
                    text:   {"type": "ready"} | {"type": "transcript", "role": "user"|"agent", "text", "final"}
                            | {"type": "tool", "name", "phase": "call"|"result", "result"?}
                            | {"type": "state", "state"} | {"type": "interrupted"} | {"type": "error", "detail"}

Write safety in live mode: the whole connection is one ADK invocation, so each finished transcription of
technician speech advances a turn counter (agents/fieldops_agent/live.py). The write gate only lets
submit_visit through when the read-back was made in an earlier technician turn, exactly like text mode.
"""

import asyncio
import contextlib
import json
import logging
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google.adk.agents.live_request_queue import LiveRequestQueue
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.genai import types

from agents.fieldops_agent import live
from agents.fieldops_agent import tools as t
from agents.fieldops_agent.agent import live_agent
from app import agent_runtime as rt
from app.auth import Actor
from app.db import SessionLocal
from app.errors import ServiceError
from app.schemas import AgentTurnRequest
from app.services import telemetry

log = logging.getLogger(__name__)

MIC_MIME = "audio/pcm;rate=16000"
MAX_AUDIO_FRAME = 64 * 1024
PHOTO_NOTE = "I attached a photo of the fault."
CONFIRM_NOTE = "Yes, that's correct. Submit it."

live_runner = Runner(app_name=rt.APP_NAME, agent=live_agent, session_service=rt.session_service)


def _run_config() -> RunConfig:
    return RunConfig(
        streaming_mode=StreamingMode.BIDI,
        response_modalities=[types.Modality.AUDIO],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )


class LiveSession:
    def __init__(self, ws: WebSocket, actor: Actor, session_id: str, visit_id: str):
        self.ws, self.actor, self.session_id, self.visit_id = ws, actor, session_id, visit_id
        self.queue = LiveRequestQueue()
        self.signals: live.LiveSignals | None = None
        self.usage = {"audio": 0, "text_image": 0, "output": 0}

    async def send(self, msg: dict[str, Any]) -> None:
        await self.ws.send_text(json.dumps(msg, default=str))

    async def state(self) -> dict[str, Any]:
        session = await rt.session_service.get_session(
            app_name=rt.APP_NAME, user_id=self.actor.id, session_id=self.session_id
        )
        return dict(session.state) if session else {}

    def new_user_turn(self) -> None:
        assert self.signals is not None
        self.signals.user_turn += 1

    # ---------------------------------------------------------------- browser -> model

    async def upstream(self) -> None:
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if data := msg.get("bytes"):
                if len(data) <= MAX_AUDIO_FRAME:
                    self.queue.send_realtime(types.Blob(data=data, mime_type=MIC_MIME))
                continue
            try:
                cmd = json.loads(msg.get("text") or "{}")
            except json.JSONDecodeError:
                await self.send({"type": "error", "detail": "Messages must be JSON."})
                continue
            kind = cmd.get("type")
            if kind == "stop":
                return
            try:
                if kind == "photo":
                    await self.attach_photo(str(cmd.get("photo_id") or ""))
                elif kind == "confirm":
                    await self.confirm()
                elif kind == "text" and str(cmd.get("text") or "").strip():
                    self.say(str(cmd["text"])[:2000])
            except ServiceError as exc:
                await self.send({"type": "error", "code": exc.code, "detail": exc.detail})

    def say(self, text: str) -> None:
        """Typed text or a UI action spoken on the technician's behalf: a new technician turn."""
        self.new_user_turn()
        self.queue.send_content(types.Content(role="user", parts=[types.Part(text=text)]))

    async def attach_photo(self, photo_id: str) -> None:
        delta = await asyncio.to_thread(rt.photo_delta, self.actor, self.visit_id, photo_id)
        assert self.signals is not None
        self.signals.pending_state.update(delta)  # applied before the model's next tool call
        await self.send({"type": "state", "state": rt.state_view({**await self.state(), **delta})})
        self.say(PHOTO_NOTE)

    async def confirm(self) -> None:
        assert self.signals is not None
        state = {**await self.state(), **self.signals.pending_state}
        if not state.get(t.PROPOSAL) or state.get(t.VISIT_RESULT):
            raise ServiceError(409, "nothing_to_confirm", "There is no read-back awaiting confirmation")
        self.say(CONFIRM_NOTE)

    # ---------------------------------------------------------------- model -> browser

    async def downstream(self) -> None:
        async for event in live_runner.run_live(
            user_id=self.actor.id,
            session_id=self.session_id,
            live_request_queue=self.queue,
            run_config=_run_config(),
        ):
            if event.error_code:
                await self.send({"type": "error", "detail": event.error_message or event.error_code})
                continue

            if (tr := event.input_transcription) and tr.text and tr.finished:
                # One finished transcription per spoken segment, delivered before the tool calls it triggers.
                self.new_user_turn()
                await self.send({"type": "transcript", "role": "user", "text": tr.text.strip(), "final": True})
            if (tr := event.output_transcription) and tr.text:
                await self.send(
                    {"type": "transcript", "role": "agent", "text": tr.text, "final": not event.partial}
                )

            for part in (event.content.parts if event.content else None) or []:
                if part.inline_data and part.inline_data.data and (part.inline_data.mime_type or "").startswith(
                    "audio/"
                ):
                    await self.ws.send_bytes(part.inline_data.data)

            for call in event.get_function_calls():
                await self.send({"type": "tool", "phase": "call", "name": call.name})
            responses = event.get_function_responses()
            for resp in responses:
                await self.send(
                    {"type": "tool", "phase": "result", "name": resp.name, "result": rt.summarize(resp.response)}
                )
            if responses:
                await self.send({"type": "state", "state": rt.state_view(await self.state())})

            if event.interrupted:
                await self.send({"type": "interrupted"})
            if event.usage_metadata and not event.partial:
                rt.add_usage(self.usage, event.usage_metadata)

    # ---------------------------------------------------------------- lifecycle

    async def run(self) -> None:
        lock = rt.session_lock(self.actor, self.session_id)
        if lock.locked():
            await self.send({"type": "error", "detail": "This conversation is busy. Try again in a moment."})
            return
        async with lock:
            delta = await rt.prepare_session(
                self.actor, AgentTurnRequest(session_id=self.session_id, visit_id=self.visit_id)
            )
            self.signals = live.open_session(self.actor.id, self.session_id)
            self.signals.pending_state.update(delta)
            await self.send({"type": "ready", "state": rt.state_view({**await self.state(), **delta})})

            up = asyncio.create_task(self.upstream())
            down = asyncio.create_task(self.downstream())
            try:
                done, _ = await asyncio.wait({up, down}, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if (exc := task.exception()) and not isinstance(exc, WebSocketDisconnect):
                        raise exc
            except Exception as exc:  # report any model/transport failure to the client
                log.exception("live session failed")
                with contextlib.suppress(Exception):
                    await self.send({"type": "error", "detail": f"Voice session failed: {exc}"})
            finally:
                self.queue.close()
                for task in (up, down):
                    task.cancel()
                await asyncio.gather(up, down, return_exceptions=True)
                live.close_session(self.actor.id, self.session_id)
                with SessionLocal.begin() as s:
                    telemetry.record_usage(
                        s,
                        self.session_id,
                        audio_tokens=self.usage["audio"],
                        text_image_tokens=self.usage["text_image"],
                        output_tokens=self.usage["output"],
                    )
