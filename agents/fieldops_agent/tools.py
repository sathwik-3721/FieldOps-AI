"""ADK tools: thin adapters from the agent to app.services.

Trust-boundary rules enforced here:
  * The actor, visit_id and photo_id come from session state (set by the server), never from LLM args.
  * Grounded facts (resolved ids, stock, verdicts) are written to state by tools; `submit_visit`
    takes NO arguments and submits only what is already grounded in the confirmed proposal.
  * Idempotency keys are derived from visit_id server-side; the LLM never sees or invents them.
Each tool delegates to a plain `*_impl(state, ...)` function so the logic is unit-testable without an LLM.
"""

import asyncio
from collections.abc import MutableMapping
from typing import Any

from google.adk.tools import ToolContext

from app.auth import Actor
from app.db import SessionLocal
from app.errors import ServiceError
from app.idempotency import request_hash, run_idempotent
from app.schemas import PartLine, VerifyFaultRequest, VisitSubmission
from app.services import catalog, queries, vision, visits
from app.services.sync import VISITS_ENDPOINT

from . import live

State = MutableMapping[str, Any]

# State keys
USER_ID, USER_ROLE, VISIT_ID, PHOTO_ID = "user_id", "user_role", "visit_id", "photo_id"
RESOLVED, INVENTORY, VERIFICATION = "resolved", "inventory", "verification"
PROPOSAL, PROPOSAL_INVOCATION, CONFIRMED, VISIT_RESULT = (
    "proposal", "proposal_invocation", "confirmed", "visit_result",
)

GROUNDED_KEYS = (RESOLVED, INVENTORY, VERIFICATION, PROPOSAL, PROPOSAL_INVOCATION, CONFIRMED, VISIT_RESULT)

_vision_client: vision.VisionClient | None = None


def set_vision_client(client: vision.VisionClient | None) -> None:
    """Test hook: inject a fake vision client."""
    global _vision_client
    _vision_client = client


def _vision() -> vision.VisionClient:
    return _vision_client or vision.get_vision_client()


def _actor(state: State) -> Actor:
    return Actor(id=state[USER_ID], role=state[USER_ROLE])


def _invalidate_proposal(state: State) -> None:
    """Any change to grounded facts voids a pending read-back; the technician must re-confirm."""
    state[PROPOSAL] = None
    state[PROPOSAL_INVOCATION] = None
    state[CONFIRMED] = False


def _error(exc: ServiceError) -> dict:
    return {"ok": False, "error": exc.code, "detail": exc.detail}


# ---------------------------------------------------------------- implementations


def resolve_site_and_asset_impl(state: State, site: str, asset: str) -> dict:
    with SessionLocal() as s:
        result = catalog.resolve_site_and_asset(s, site, asset)
    state[RESOLVED] = result if result["matched"] else None
    _invalidate_proposal(state)
    return result


def check_inventory_impl(state: State, part_name: str, quantity: int) -> dict:
    if quantity <= 0:
        return {"ok": False, "error": "invalid_quantity", "detail": "Quantity must be a positive whole number"}
    with SessionLocal() as s:
        result = catalog.check_inventory(s, part_name, quantity)
    state[INVENTORY] = result if result["matched"] else None
    _invalidate_proposal(state)
    return result


def verify_attached_photo_impl(state: State, spoken_asset: str, spoken_fault: str, spoken_part: str) -> dict:
    photo_id, visit_id = state.get(PHOTO_ID), state[VISIT_ID]
    if not photo_id:
        return {"ok": False, "error": "no_photo", "detail": "No photo is attached to this visit"}
    req = VerifyFaultRequest(
        visit_id=visit_id,
        photo_id=photo_id,
        spoken_asset=spoken_asset,
        spoken_fault=spoken_fault,
        spoken_part=spoken_part or None,
    )
    actor, client = _actor(state), _vision()
    try:
        res = run_idempotent(
            key=f"agent:verify:{visit_id}:{photo_id}:{request_hash(req)[:16]}",
            actor=actor,
            endpoint="POST /api/vision/verify-fault",
            payload=req,
            handler=lambda s: (201, vision.verify_fault(s, actor, client, req)),
        )
    except ServiceError as exc:
        return _error(exc)
    state[VERIFICATION] = res.body
    _invalidate_proposal(state)
    return res.body


def propose_visit_impl(state: State, invocation_id: str, fault_summary: str, work_performed: str = "") -> dict:
    """Build the read-back. Fails (with what is missing) unless every field is grounded."""
    missing: list[str] = []
    resolved, inventory = state.get(RESOLVED), state.get(INVENTORY)
    if state.get(VISIT_RESULT):
        return {"ok": False, "error": "visit_already_submitted", "visit": state[VISIT_RESULT]}
    if not resolved:
        missing.append("site and asset (call resolve_site_and_asset until matched)")
    if not fault_summary or len(fault_summary.strip()) < 3:
        missing.append("fault description")
    if inventory and not inventory.get("in_stock"):
        return {
            "ok": False,
            "error": "insufficient_stock",
            "detail": f"Only {inventory['available_qty']} x {inventory['name']} available",
        }
    if state.get(PHOTO_ID) and not state.get(VERIFICATION):
        missing.append("photo verification (call verify_attached_photo first)")
    if missing:
        return {"ok": False, "error": "missing_fields", "missing": missing}

    verification = state.get(VERIFICATION)
    part = (
        {"item_id": inventory["item_id"], "name": inventory["name"], "quantity": inventory["requested_qty"]}
        if inventory
        else None
    )
    approval_expected = bool(
        (inventory and inventory.get("approval_required"))
        or (verification and verification.get("escalate_approval"))
    )
    proposal = {
        "site_id": resolved["site_id"],
        "site_name": resolved["site_name"],
        "asset_id": resolved["asset_id"],
        "asset_name": resolved["asset_name"],
        "fault_summary": fault_summary.strip(),
        "work_performed": (work_performed or "").strip(),
        "part": part,
        "visual_verdict": verification.get("voice_visual_match") if verification else None,
        "approval_expected": approval_expected,
    }
    state[PROPOSAL] = proposal
    state[PROPOSAL_INVOCATION] = invocation_id
    state[CONFIRMED] = False
    return {"ok": True, "awaiting_confirmation": True, "proposal": proposal}


def submit_visit_impl(state: State) -> dict:
    """Write path. Only reachable through the write gate (callbacks.write_gate)."""
    proposal, visit_id = state[PROPOSAL], state[VISIT_ID]
    verification = state.get(VERIFICATION)
    sub = VisitSubmission(
        visit_id=visit_id,
        site_id=proposal["site_id"],
        asset_id=proposal["asset_id"],
        fault_summary=proposal["fault_summary"],
        work_performed=proposal["work_performed"],
        part=PartLine(item_id=proposal["part"]["item_id"], quantity=proposal["part"]["quantity"])
        if proposal["part"]
        else None,
        verification_id=verification["verification_id"] if verification else None,
    )
    actor = _actor(state)
    try:
        res = run_idempotent(
            key=f"visit:{visit_id}",
            actor=actor,
            endpoint=VISITS_ENDPOINT,
            payload=sub,
            handler=lambda s: (201, visits.submit(s, actor, sub)),
        )
    except ServiceError as exc:
        _invalidate_proposal(state)
        return _error(exc)
    state[VISIT_RESULT] = res.body
    state[CONFIRMED] = False
    return {"ok": True, **res.body}


def _strip_photos(obj: Any) -> Any:
    """Never send base64 photo data back to the model."""
    if isinstance(obj, dict):
        return {k: _strip_photos(v) for k, v in obj.items() if k != "photo_data_url"}
    if isinstance(obj, list):
        return [_strip_photos(v) for v in obj]
    return obj


def get_visit_status_impl(state: State) -> dict:
    with SessionLocal() as s:
        return _strip_photos(queries.get_visit(s, state[VISIT_ID]))


# ---------------------------------------------------------------- ADK tool functions


async def resolve_site_and_asset(site: str, asset: str, tool_context: ToolContext) -> dict:
    """Resolve the spoken site (e.g. "Plant A") and asset (e.g. "conveyor motor" or code "CM-101")
    to database ids. Returns matched=true with ids, or matched=false with candidates to ask about."""
    live.sync(tool_context)
    return await asyncio.to_thread(resolve_site_and_asset_impl, tool_context.state, site, asset)


async def check_inventory(part_name: str, quantity: int, tool_context: ToolContext) -> dict:
    """Check stock for a spare part. Returns available_qty, in_stock and approval_required.
    Use the singular part name, e.g. "bearing", and the exact quantity the technician said."""
    live.sync(tool_context)
    return await asyncio.to_thread(check_inventory_impl, tool_context.state, part_name, quantity)


async def verify_attached_photo(
    spoken_asset: str, spoken_fault: str, spoken_part: str, tool_context: ToolContext
) -> dict:
    """Cross-check the attached fault photo against what the technician said. Returns
    voice_visual_match (MATCH/MISMATCH/INCONCLUSIVE), severity, confidence and escalate_approval.
    Pass an empty string for spoken_part if no part was requested."""
    live.sync(tool_context)
    return await asyncio.to_thread(
        verify_attached_photo_impl, tool_context.state, spoken_asset, spoken_fault, spoken_part
    )


async def propose_visit(fault_summary: str, work_performed: str, tool_context: ToolContext) -> dict:
    """Prepare the visit for confirmation once site/asset are resolved (and part stock checked,
    photo verified if attached). Returns the exact details to read back to the technician.
    Nothing is saved until the technician confirms in their NEXT message."""
    epoch = live.sync(tool_context)
    return propose_visit_impl(tool_context.state, epoch, fault_summary, work_performed)


async def submit_visit(tool_context: ToolContext) -> dict:
    """Save the confirmed visit: creates the work order and part request. Call ONLY after the
    technician explicitly confirmed the read-back in a new message. Takes no arguments."""
    live.sync(tool_context)
    return await asyncio.to_thread(submit_visit_impl, tool_context.state)


async def get_visit_status(tool_context: ToolContext) -> dict:
    """Get the current status of this visit's work order and part request (e.g. after approval)."""
    live.sync(tool_context)
    return await asyncio.to_thread(get_visit_status_impl, tool_context.state)


ALL_TOOLS = [
    resolve_site_and_asset,
    check_inventory,
    verify_attached_photo,
    propose_visit,
    submit_visit,
    get_visit_status,
]
