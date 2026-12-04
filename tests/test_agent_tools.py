"""Agent tools + write gate, exercised without an LLM (deterministic).

Simulates the tool sequences Gemini would produce for flows F1/F2/F5/F6/F7 and proves the gate
blocks any write that is ungrounded or unconfirmed.
"""

import pytest

from agents.fieldops_agent import tools as t
from agents.fieldops_agent.callbacks import check_write_gate
from app.schemas import VisionVerdict
from tests.conftest import PNG_B64, FakeVision, key, new_visit_id, stock


@pytest.fixture
def vision_fake():
    fake = FakeVision()
    t.set_vision_client(fake)
    yield fake
    t.set_vision_client(None)


def new_state(**extra) -> dict:
    return {
        t.USER_ID: "tech-01",
        t.USER_ROLE: "technician",
        t.VISIT_ID: new_visit_id(),
        t.CONFIRMED: False,
        **extra,
    }


def submit_through_gate(state: dict, invocation_id: str) -> dict:
    """What ADK does: run the before_tool_callback, then the tool if not blocked."""
    blocked = check_write_gate(state, invocation_id)
    return blocked if blocked else t.submit_visit_impl(state)


def attach_photo(client, state: dict) -> None:
    r = client.post(
        "/api/photos",
        json={"visit_id": state[t.VISIT_ID], "image_base64": PNG_B64, "mime_type": "image/png"},
        headers={"X-User-Id": "tech-01", "X-User-Role": "technician", "Idempotency-Key": key()},
    )
    state[t.PHOTO_ID] = r.json()["photo_id"]


def test_f1_controlled_part_with_photo_needs_confirmation_then_pends(client, vision_fake):
    state = new_state()
    attach_photo(client, state)
    assert t.resolve_site_and_asset_impl(state, "Plant A", "conveyor motor")["matched"]
    inv = t.check_inventory_impl(state, "bearings", 2)
    assert inv["in_stock"] and inv["approval_required"]

    # photo attached but not verified yet -> no proposal
    assert t.propose_visit_impl(state, "inv-1", "Bearing noise")["error"] == "missing_fields"
    assert t.verify_attached_photo_impl(state, "Conveyor motor", "bearing noise", "bearing")["voice_visual_match"] == "MATCH"

    prop = t.propose_visit_impl(state, "inv-1", "Bearing noise and overheating")
    assert prop["ok"] and prop["proposal"]["approval_expected"]

    # same invocation as the read-back -> blocked; nothing written
    assert submit_through_gate(state, "inv-1")["reason"] == "awaiting_confirmation"
    assert stock("item-bearing") == (8, 0)

    # technician confirms in the next turn
    res = submit_through_gate(state, "inv-2")
    assert res["ok"] and res["part_request"]["status"] == "PENDING_APPROVAL"
    assert res["work_order_status"] == "AWAITING_APPROVAL"
    assert res["verification"]["voice_visual_match"] == "MATCH"
    assert stock("item-bearing") == (8, 0)

    # retried submit -> blocked as already submitted (and idempotent underneath anyway)
    assert submit_through_gate(state, "inv-3")["reason"] == "already_submitted"


def test_f2_mismatch_photo_escalates_standard_part(client, vision_fake):
    vision_fake.verdict = VisionVerdict(
        voice_visual_match="MISMATCH", severity="MEDIUM", confidence=0.9,
        visual_observation="Frayed drive belt visible.",
    )
    state = new_state()
    attach_photo(client, state)
    t.resolve_site_and_asset_impl(state, "plant a", "CM-101")
    t.check_inventory_impl(state, "M8 bolt", 2)
    assert t.verify_attached_photo_impl(state, "Conveyor motor", "loose mount", "M8 bolt")["escalate_approval"]
    assert t.propose_visit_impl(state, "inv-1", "Loose motor mount")["proposal"]["approval_expected"]
    res = submit_through_gate(state, "inv-2")
    assert res["part_request"]["status"] == "PENDING_APPROVAL"
    assert "Frayed drive belt" in res["part_request"]["escalation_reason"]
    assert stock("item-bolt") == (50, 0)


def test_f5_auto_approved_part_reserves_after_ui_confirm(client):
    state = new_state()
    t.resolve_site_and_asset_impl(state, "Plant B", "air compressor")
    t.check_inventory_impl(state, "M8 Bolt", 2)
    t.propose_visit_impl(state, "inv-1", "Loose panel bolts")
    state[t.CONFIRMED] = True  # UI Confirm button, same invocation
    res = submit_through_gate(state, "inv-1")
    assert res["part_request"]["status"] == "RESERVED"
    assert stock("item-bolt") == (50, 2)


def test_f6_missing_fields_never_write(client):
    state = new_state()
    # "Motor making noise, need bearings": no site resolved, no quantity checked
    assert t.propose_visit_impl(state, "inv-1", "Motor making noise")["error"] == "missing_fields"
    assert submit_through_gate(state, "inv-2")["reason"] == "no_grounded_proposal"
    # ambiguous site -> not grounded
    assert t.resolve_site_and_asset_impl(state, "Plant", "motor")["matched"] is False
    assert submit_through_gate(state, "inv-3")["blocked"]
    assert stock("item-bearing") == (8, 0)


def test_f7_out_of_stock_cannot_be_proposed(client):
    state = new_state()
    t.resolve_site_and_asset_impl(state, "Plant A", "hydraulic pump")
    inv = t.check_inventory_impl(state, "hydraulic seal", 5)
    assert inv["in_stock"] is False and inv["available_qty"] == 1
    assert t.propose_visit_impl(state, "inv-1", "Leaking seal")["error"] == "insufficient_stock"
    assert submit_through_gate(state, "inv-2")["reason"] == "no_grounded_proposal"
    assert stock("item-seal") == (1, 0)


def test_correction_after_readback_invalidates_proposal(client):
    state = new_state()
    t.resolve_site_and_asset_impl(state, "Plant A", "conveyor motor")
    t.check_inventory_impl(state, "M8 Bolt", 2)
    t.propose_visit_impl(state, "inv-1", "Loose bolts")
    t.check_inventory_impl(state, "M8 Bolt", 4)  # "actually, four"
    assert submit_through_gate(state, "inv-2")["reason"] == "no_grounded_proposal"
    t.propose_visit_impl(state, "inv-2", "Loose bolts")
    assert submit_through_gate(state, "inv-3")["part_request"]["quantity"] == 4


def test_supervisor_session_cannot_write(client):
    state = new_state(**{t.USER_ID: "sup-01", t.USER_ROLE: "supervisor"})
    assert check_write_gate(state, "inv-1")["reason"] == "no_technician_session"


def test_status_tool_never_returns_photo_data(client, vision_fake):
    state = new_state()
    attach_photo(client, state)
    t.resolve_site_and_asset_impl(state, "Plant A", "conveyor motor")
    t.verify_attached_photo_impl(state, "Conveyor motor", "noise", "")
    t.propose_visit_impl(state, "inv-1", "Noise from motor")
    submit_through_gate(state, "inv-2")
    status = t.get_visit_status_impl(state)
    assert status["submitted"] and "photo_data_url" not in str(status)
