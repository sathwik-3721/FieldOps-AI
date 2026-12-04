"""Visit submission: work order + optional part request in ONE transaction.

This is the only place the approval rule lives. The visual verdict is looked up by the
server from the visit itself, so a caller (or the LLM) omitting `verification_id`
cannot bypass mismatch escalation.
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Actor
from app.errors import ServiceError
from app.ids import new_id
from app.models import Asset, FaultVerification, InventoryItem, PartRequest, Site, WorkOrder
from app.schemas import VisitSubmission
from app.services import audit, photos, vision


@dataclass(frozen=True)
class ApprovalOutcome:
    required: bool
    reasons: list[str] = field(default_factory=list)
    visual_escalation: str | None = None


def decide_approval(item: InventoryItem, quantity: int, verification: FaultVerification | None) -> ApprovalOutcome:
    reasons: list[str] = []
    if item.requires_approval:
        reasons.append(f"{item.name} is a controlled part")
    if quantity > item.approval_threshold:
        reasons.append(f"Quantity {quantity} exceeds auto-approval threshold of {item.approval_threshold}")

    visual: str | None = None
    if verification is not None and vision.needs_visual_escalation(
        verification.voice_visual_match, verification.confidence
    ):
        if verification.voice_visual_match == "MISMATCH":
            visual = f"Photo contradicts spoken report: {verification.visual_observation}"
        else:
            visual = (
                f"Photo inconclusive (confidence {verification.confidence:.2f}): "
                f"{verification.visual_observation}"
            )
        reasons.append(visual)

    return ApprovalOutcome(required=bool(reasons), reasons=reasons, visual_escalation=visual)


def _lock_available(session: Session, item_id: str, quantity: int) -> InventoryItem:
    item = session.get(InventoryItem, item_id, with_for_update=True)
    if item is None:
        raise ServiceError(422, "unknown_item", f"Inventory item {item_id} not found")
    available = item.stock_qty - item.reserved_qty
    if available < quantity:
        raise ServiceError(
            409,
            "insufficient_stock",
            f"Only {available} x {item.name} available; {quantity} requested",
        )
    return item


def submit(session: Session, actor: Actor, sub: VisitSubmission) -> dict:
    photos.ensure_visit(session, actor, sub.visit_id)

    if session.scalars(select(WorkOrder.id).where(WorkOrder.visit_id == sub.visit_id)).first():
        raise ServiceError(409, "visit_already_submitted", f"Visit {sub.visit_id} was already submitted")

    site = session.get(Site, sub.site_id)
    asset = session.get(Asset, sub.asset_id)
    if site is None or asset is None or asset.site_id != site.id:
        raise ServiceError(422, "invalid_site_asset", "site_id/asset_id do not identify an asset at that site")

    verification = vision.latest_for_visit(session, sub.visit_id)
    if sub.verification_id and (verification is None or verification.id != sub.verification_id):
        hinted = session.get(FaultVerification, sub.verification_id)
        if hinted is None or hinted.visit_id != sub.visit_id:
            raise ServiceError(422, "invalid_verification", "verification_id does not belong to this visit")

    wo = WorkOrder(
        id=new_id("WO"),
        visit_id=sub.visit_id,
        site_id=site.id,
        asset_id=asset.id,
        technician_id=actor.id,
        fault_summary=sub.fault_summary,
        work_performed=sub.work_performed,
        status="OPEN",
    )
    audit_refs: list[str] = []
    result: dict = {
        "visit_id": sub.visit_id,
        "work_order_id": wo.id,
        "site_id": site.id,
        "asset_id": asset.id,
        "verification": vision.verification_view(verification) if verification else None,
        "part_request": None,
    }

    pr: PartRequest | None = None
    if sub.part is not None:
        item = _lock_available(session, sub.part.item_id, sub.part.quantity)
        decision = decide_approval(item, sub.part.quantity, verification)
        pr = PartRequest(
            id=new_id("PR"),
            work_order_id=wo.id,
            item_id=item.id,
            verification_id=verification.id if verification else None,
            requested_by=actor.id,
            quantity=sub.part.quantity,
            status="PENDING_APPROVAL" if decision.required else "RESERVED",
            escalation_reason=decision.visual_escalation,
        )
        if decision.required:
            wo.status = "AWAITING_APPROVAL"
        else:
            item.reserved_qty += sub.part.quantity
            wo.status = "PARTS_RESERVED"
        result["part_request"] = {
            "part_request_id": pr.id,
            "item_id": item.id,
            "item_name": item.name,
            "quantity": pr.quantity,
            "status": pr.status,
            "approval_reasons": decision.reasons,
            "escalation_reason": pr.escalation_reason,
            "available_qty_after": item.stock_qty - item.reserved_qty,
        }

    session.add(wo)
    session.flush()  # work order must exist before the part request FK
    audit_refs.append(
        audit.record(
            session,
            actor,
            action="WORK_ORDER_CREATED",
            entity_type="work_order",
            entity_id=wo.id,
            status=wo.status,
            payload={"visit_id": sub.visit_id, "site_id": site.id, "asset_id": asset.id},
        )
    )
    if pr is not None:
        session.add(pr)
        session.flush()
        audit_refs.append(
            audit.record(
                session,
                actor,
                action="PART_RESERVED" if pr.status == "RESERVED" else "PART_REQUEST_PENDING_APPROVAL",
                entity_type="part_request",
                entity_id=pr.id,
                status=pr.status,
                payload={"item_id": pr.item_id, "quantity": pr.quantity, "work_order_id": wo.id},
            )
        )
        if pr.escalation_reason and verification and verification.voice_visual_match == "MISMATCH":
            audit_refs.append(
                audit.record(
                    session,
                    actor,
                    action="VISUAL_MISMATCH_ESCALATED",
                    entity_type="part_request",
                    entity_id=pr.id,
                    status=pr.status,
                    payload={"verification_id": verification.id, "reason": pr.escalation_reason},
                )
            )

    result["work_order_status"] = wo.status
    result["audit_refs"] = audit_refs
    result["audit_ref"] = audit_refs[-1]
    return result
