"""Offline queue replay. Each item goes through the SAME idempotent visit path as POST /api/visits."""

from pydantic import ValidationError

from app.auth import Actor
from app.db import SessionLocal
from app.errors import ServiceError
from app.idempotency import run_idempotent
from app.models import Asset, InventoryItem
from app.schemas import SyncBatchRequest, SyncItem, SyncItemResult, VerifyFaultRequest
from app.services import vision, visits

VISITS_ENDPOINT = "POST /api/visits"


def _verify_if_needed(actor: Actor, client: vision.VisionClient, item: SyncItem) -> None:
    """Run the vision check for a queued photo unless this visit already has a verdict."""
    if not item.photo_id:
        return
    with SessionLocal.begin() as session:
        if vision.latest_for_visit(session, item.visit.visit_id) is not None:
            return
        asset = session.get(Asset, item.visit.asset_id)
        part = session.get(InventoryItem, item.visit.part.item_id) if item.visit.part else None
        req = VerifyFaultRequest(
            visit_id=item.visit.visit_id,
            photo_id=item.photo_id,
            spoken_asset=item.spoken_asset or (asset.name if asset else item.visit.asset_id),
            spoken_fault=item.spoken_fault or item.visit.fault_summary,
            spoken_part=item.spoken_part or (part.name if part else None),
        )
        vision.verify_fault(session, actor, client, req)


def _sync_one(actor: Actor, client: vision.VisionClient, item: SyncItem) -> SyncItemResult:
    def result(outcome: str, status_code: int, body: dict) -> SyncItemResult:
        return SyncItemResult(
            idempotency_key=item.idempotency_key,
            visit_id=item.visit.visit_id,
            outcome=outcome,
            status_code=status_code,
            body=body,
        )

    try:
        _verify_if_needed(actor, client, item)
        res = run_idempotent(
            key=item.idempotency_key,
            actor=actor,
            endpoint=VISITS_ENDPOINT,
            payload=item.visit,
            handler=lambda s: (201, visits.submit(s, actor, item.visit)),
        )
    except ServiceError as exc:
        if exc.status_code == 409:
            outcome = "conflict"
        elif exc.status_code in (400, 403, 404, 413, 422):
            outcome = "invalid"
        else:
            outcome = "error"  # e.g. vision unavailable: keep queued and retry later
        return result(outcome, exc.status_code, exc.to_body())
    except ValidationError as exc:
        return result("invalid", 422, {"code": "validation_error", "detail": str(exc)})

    return result("replayed" if res.replayed else "created", 200 if res.replayed else 201, res.body)


def sync_batch(actor: Actor, client: vision.VisionClient, req: SyncBatchRequest) -> dict:
    results = [_sync_one(actor, client, item) for item in req.items]
    summary: dict[str, int] = {}
    for r in results:
        summary[r.outcome] = summary.get(r.outcome, 0) + 1
    return {"results": [r.model_dump() for r in results], "summary": summary}
