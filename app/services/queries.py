"""Read models for the UI (work orders, approval queue, audit trail, visit status)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ServiceError
from app.models import (
    Asset,
    AuditLog,
    FaultVerification,
    InventoryItem,
    PartRequest,
    Photo,
    Site,
    User,
    WorkOrder,
)
from app.services import vision


def _verification_with_photo(session: Session, v: FaultVerification | None) -> dict | None:
    if v is None:
        return None
    photo = session.get(Photo, v.photo_id)
    return {**vision.verification_view(v), "photo_data_url": photo.data_url if photo else None}


def _part_request_view(session: Session, pr: PartRequest) -> dict:
    item = session.get_one(InventoryItem, pr.item_id)
    return {
        "part_request_id": pr.id,
        "work_order_id": pr.work_order_id,
        "item_id": item.id,
        "item_name": item.name,
        "quantity": pr.quantity,
        "available_qty": item.stock_qty - item.reserved_qty,
        "status": pr.status,
        "escalation_reason": pr.escalation_reason,
        "requested_by": pr.requested_by,
        "decision_by": pr.decision_by,
        "decision_note": pr.decision_note,
        "created_at": pr.created_at,
        "updated_at": pr.updated_at,
    }


def _work_order_view(session: Session, wo: WorkOrder) -> dict:
    site = session.get_one(Site, wo.site_id)
    asset = session.get_one(Asset, wo.asset_id)
    tech = session.get_one(User, wo.technician_id)
    prs = session.scalars(
        select(PartRequest).where(PartRequest.work_order_id == wo.id).order_by(PartRequest.created_at)
    ).all()
    return {
        "work_order_id": wo.id,
        "visit_id": wo.visit_id,
        "status": wo.status,
        "site": {"site_id": site.id, "site_name": site.name},
        "asset": {"asset_id": asset.id, "asset_code": asset.code, "asset_name": asset.name},
        "technician": {"user_id": tech.id, "name": tech.name},
        "fault_summary": wo.fault_summary,
        "work_performed": wo.work_performed,
        "verification": _verification_with_photo(session, vision.latest_for_visit(session, wo.visit_id)),
        "part_requests": [_part_request_view(session, pr) for pr in prs],
        "created_at": wo.created_at,
        "updated_at": wo.updated_at,
    }


def list_work_orders(session: Session, limit: int = 50) -> list[dict]:
    rows = session.scalars(select(WorkOrder).order_by(WorkOrder.created_at.desc()).limit(limit)).all()
    return [_work_order_view(session, wo) for wo in rows]


def get_visit(session: Session, visit_id: str) -> dict:
    wo = session.scalars(select(WorkOrder).where(WorkOrder.visit_id == visit_id)).first()
    if wo is None:
        v = vision.latest_for_visit(session, visit_id)
        return {
            "visit_id": visit_id,
            "submitted": False,
            "verification": _verification_with_photo(session, v),
        }
    return {"submitted": True, **_work_order_view(session, wo)}


def list_part_requests(session: Session, status: str | None, limit: int = 50) -> list[dict]:
    q = select(PartRequest).order_by(PartRequest.created_at.desc()).limit(limit)
    if status:
        q = q.where(PartRequest.status == status)
    out = []
    for pr in session.scalars(q).all():
        wo = session.get_one(WorkOrder, pr.work_order_id)
        wo_view = _work_order_view(session, wo)
        out.append(
            {
                **_part_request_view(session, pr),
                "technician": wo_view["technician"],
                "site": wo_view["site"],
                "asset": wo_view["asset"],
                "fault_summary": wo.fault_summary,
                "verification": wo_view["verification"],
            }
        )
    return out


def get_part_request(session: Session, request_id: str) -> dict:
    pr = session.get(PartRequest, request_id)
    if pr is None:
        raise ServiceError(404, "part_request_not_found", f"Part request {request_id} not found")
    return _part_request_view(session, pr)


def list_audit(session: Session, limit: int = 50) -> list[dict]:
    rows = session.scalars(
        select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
    ).all()
    return [
        {
            "audit_id": a.id,
            "actor_id": a.actor_id,
            "actor_role": a.actor_role,
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "status": a.status,
            "payload": a.payload_json,
            "created_at": a.created_at,
        }
        for a in rows
    ]
