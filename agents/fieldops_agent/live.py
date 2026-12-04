"""Server-owned signals for Gemini Live sessions.

A live connection is ONE ADK invocation, so "confirmed in a later invocation" can't mean "the technician
spoke again". Instead the WS bridge counts technician turns here, and tools fold that count into the
confirmation epoch: a read-back made in turn N can only be submitted from turn N+1 or later.

The bridge also queues server-owned state (a newly attached photo) here, because nothing outside the
invocation can write its session state. Tools apply it on their next call, before doing anything else.
Text turns (POST /api/agent/turn) never register here and keep using the invocation id.
"""

from dataclasses import dataclass, field
from typing import Any

from google.adk.tools import ToolContext


@dataclass
class LiveSignals:
    user_turn: int = 0
    pending_state: dict[str, Any] = field(default_factory=dict)


_sessions: dict[tuple[str, str], LiveSignals] = {}


def open_session(user_id: str, session_id: str) -> LiveSignals:
    sig = _sessions[(user_id, session_id)] = LiveSignals()
    return sig


def close_session(user_id: str, session_id: str) -> None:
    _sessions.pop((user_id, session_id), None)


def sync(tool_context: ToolContext) -> str:
    """Apply queued server state and return the confirmation epoch for this tool call."""
    session = tool_context.session
    sig = _sessions.get((session.user_id, session.id))
    if sig is None:
        return tool_context.invocation_id
    if sig.pending_state:
        updates, sig.pending_state = sig.pending_state, {}
        for key, value in updates.items():
            tool_context.state[key] = value
    return f"{tool_context.invocation_id}:turn{sig.user_turn}"
