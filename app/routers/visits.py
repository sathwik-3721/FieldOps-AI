from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth import AnyUser, Technician
from app.db import get_session
from app.idempotency import require_idempotency_key, run_idempotent
from app.schemas import SyncBatchRequest, VisitSubmission
from app.services import queries, sync, vision, visits

router = APIRouter(prefix="/api", tags=["visits"])
DB = Annotated[Session, Depends(get_session)]
IdemKey = Annotated[str, Depends(require_idempotency_key)]
Vision = Annotated[vision.VisionClient, Depends(vision.get_vision_client)]


@router.post("/visits", status_code=201)
def submit_visit(actor: Technician, key: IdemKey, body: VisitSubmission) -> JSONResponse:
    return run_idempotent(
        key=key,
        actor=actor,
        endpoint=sync.VISITS_ENDPOINT,
        payload=body,
        handler=lambda s: (201, visits.submit(s, actor, body)),
    ).to_response()


@router.get("/visits/{visit_id}")
def get_visit(_: AnyUser, db: DB, visit_id: str) -> dict:
    return queries.get_visit(db, visit_id)


@router.get("/work-orders")
def list_work_orders(_: AnyUser, db: DB, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict]:
    return queries.list_work_orders(db, limit)


@router.post("/sync/batch")
def sync_batch(actor: Technician, _key: IdemKey, client: Vision, body: SyncBatchRequest) -> dict:
    """Replays offline-queued visits. Dedupe is per item (each item carries its own key)."""
    return sync.sync_batch(actor, client, body)
