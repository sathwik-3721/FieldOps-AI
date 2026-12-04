"""Deterministic write gate (before_tool_callback).

`submit_visit` runs only if ALL hold:
  1. A proposal exists (every field was grounded by tools; see tools.propose_visit_impl).
  2. The technician confirmed it: either the UI Confirm button (server sets state["confirmed"]) or a
     NEW user message after the read-back (the proposal was made in an earlier epoch: an earlier
     invocation for text turns, an earlier technician turn for Gemini Live; see live.py).
     The model can therefore never propose and write in the same turn; a human must speak
     (or tap) in between. A single noisy utterance can never cause a write.
  3. The visit was not already submitted.
Returning a dict skips the tool and hands that dict to the model as the tool result.
"""

from collections.abc import Mapping
from typing import Any

from google.adk.tools import BaseTool, ToolContext

from . import live
from . import tools as t

WRITE_TOOLS = {"submit_visit"}


def check_write_gate(state: Mapping[str, Any], epoch: str) -> dict | None:
    if not state.get(t.USER_ID) or state.get(t.USER_ROLE) != "technician" or not state.get(t.VISIT_ID):
        return {"blocked": True, "reason": "no_technician_session", "instruction": "Cannot save from this session."}
    if state.get(t.VISIT_RESULT):
        return {"blocked": True, "reason": "already_submitted", "visit": state[t.VISIT_RESULT]}
    if not state.get(t.PROPOSAL):
        return {
            "blocked": True,
            "reason": "no_grounded_proposal",
            "instruction": "Resolve site/asset, check stock, verify any photo, then call propose_visit "
            "and read the details back to the technician.",
        }
    confirmed_by_ui = bool(state.get(t.CONFIRMED))
    confirmed_in_later_turn = state.get(t.PROPOSAL_INVOCATION) not in (None, epoch)
    if not (confirmed_by_ui or confirmed_in_later_turn):
        return {
            "blocked": True,
            "reason": "awaiting_confirmation",
            "instruction": "Read the proposal back and wait for the technician to confirm in their next message.",
        }
    return None


def write_gate(tool: BaseTool, args: dict[str, Any], tool_context: ToolContext) -> dict | None:
    if tool.name not in WRITE_TOOLS:
        return None
    return check_write_gate(tool_context.state, live.sync(tool_context))
