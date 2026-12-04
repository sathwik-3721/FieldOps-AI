from sqlalchemy.orm import Session

from app.auth import Actor
from app.errors import ServiceError
from app.models import InventoryItem, PartRequest, WorkOrder
from app.schemas import ApprovalDecision
from app.services import audit


def decide(session: Session, actor: Actor, request_id: str, req: ApprovalDecision) -> dict:
    """Supervisor decision. Approve re-checks stock under row locks before reserving."""
    pr = session.get(PartRequest, request_id, with_for_update=True)
    if pr is None:
        raise ServiceError(404, "part_request_not_found", f"Part request {request_id} not found")
    if pr.status != "PENDING_APPROVAL":
        raise ServiceError(409, "already_decided", f"Part request {request_id} is already {pr.status}")

    wo = session.get_one(WorkOrder, pr.work_order_id, with_for_update=True)
    item = session.get_one(InventoryItem, pr.item_id, with_for_update=True)

    if req.decision == "APPROVE":
        available = item.stock_qty - item.reserved_qty
        if available < pr.quantity:
            raise ServiceError(
                409,
                "insufficient_stock",
                f"Only {available} x {item.name} available; cannot reserve {pr.quantity}",
            )
        item.reserved_qty += pr.quantity
        pr.status = "RESERVED"
        wo.status = "PARTS_RESERVED"
        action = "PART_REQUEST_APPROVED"
    else:
        pr.status = "REJECTED"
        wo.status = "REJECTED"
        action = "PART_REQUEST_REJECTED"

    pr.decision_by = actor.id
    pr.decision_note = req.note or None
    audit_ref = audit.record(
        session,
        actor,
        action=action,
        entity_type="part_request",
        entity_id=pr.id,
        status=pr.status,
        payload={"item_id": item.id, "quantity": pr.quantity, "note": req.note},
    )
    return {
        "part_request_id": pr.id,
        "status": pr.status,
        "work_order_id": wo.id,
        "work_order_status": wo.status,
        "item_id": item.id,
        "quantity": pr.quantity,
        "available_qty_after": item.stock_qty - item.reserved_qty,
        "audit_ref": audit_ref,
    }
