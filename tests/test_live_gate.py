"""Gemini Live write gate: one invocation per connection, so technician turns are the confirmation epoch.

Exercised without a model: a fake ToolContext stands in for ADK, and the WS bridge's turn counter is
advanced by hand exactly where the bridge advances it (each finished technician transcription).
"""

from types import SimpleNamespace

import pytest
from starlette.websockets import WebSocketDisconnect

from agents.fieldops_agent import live
from agents.fieldops_agent import tools as t
from agents.fieldops_agent.callbacks import write_gate
from tests.conftest import new_visit_id, stock

SUBMIT = SimpleNamespace(name="submit_visit")
SESSION = "live-session-1"


@pytest.fixture
def ctx():
    state = {t.USER_ID: "tech-01", t.USER_ROLE: "technician", t.VISIT_ID: new_visit_id(), t.CONFIRMED: False}
    signals = live.open_session("tech-01", SESSION)
    yield SimpleNamespace(
        state=state,
        invocation_id="live-inv",  # constant for the whole connection
        session=SimpleNamespace(user_id="tech-01", id=SESSION),
        signals=signals,
    )
    live.close_session("tech-01", SESSION)


def grounded_proposal(ctx) -> None:
    t.resolve_site_and_asset_impl(ctx.state, "Plant B", "air compressor")
    t.check_inventory_impl(ctx.state, "M8 bolt", 2)
    assert t.propose_visit_impl(ctx.state, live.sync(ctx), "Sheared panel bolts")["ok"]


def submit(ctx) -> dict:
    return write_gate(SUBMIT, {}, ctx) or t.submit_visit_impl(ctx.state)


def test_live_submit_in_same_technician_turn_is_blocked(client, ctx):
    ctx.signals.user_turn = 1  # the report
    grounded_proposal(ctx)
    assert submit(ctx)["reason"] == "awaiting_confirmation"
    assert stock("item-bolt") == (50, 0)


def test_live_submit_after_technician_speaks_again_is_allowed(client, ctx):
    ctx.signals.user_turn = 1
    grounded_proposal(ctx)
    ctx.signals.user_turn = 2  # "yes, submit it"
    res = submit(ctx)
    assert res["ok"] and res["part_request"]["status"] == "RESERVED"
    assert stock("item-bolt") == (50, 2)


def test_live_photo_attached_mid_session_voids_pending_readback(client, ctx):
    ctx.signals.user_turn = 1
    grounded_proposal(ctx)
    ctx.signals.pending_state.update({t.PHOTO_ID: "PH-NEW", t.VERIFICATION: None, t.PROPOSAL: None,
                                      t.PROPOSAL_INVOCATION: None, t.CONFIRMED: False})
    ctx.signals.user_turn = 2
    assert submit(ctx)["reason"] == "no_grounded_proposal"  # applied before the gate decided
    assert ctx.state[t.PHOTO_ID] == "PH-NEW" and not ctx.signals.pending_state


def test_text_turns_are_unaffected_by_live_registry(client):
    state_ctx = SimpleNamespace(state={}, invocation_id="inv-9", session=SimpleNamespace(user_id="tech-01", id="other"))
    assert live.sync(state_ctx) == "inv-9"


@pytest.mark.parametrize(
    "query",
    [
        "visit_id=visit-0001&user_id=sup-01&role=supervisor",
        "visit_id=visit-0001&user_id=tech-01&role=supervisor",
        "visit_id=visit-0001",
        "visit_id=short&user_id=tech-01&role=technician",
    ],
)
def test_voice_socket_rejects_non_technicians_and_bad_ids(client, query):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"/ws/voice/session-0001?{query}") as ws:
        ws.receive_text()
