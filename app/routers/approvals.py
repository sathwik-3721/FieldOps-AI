from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth import AnyUser, Supervisor
from app.db import get_session
from app.idempotency import require_idempotency_key, run_idempotent
from app.schemas import ApprovalDecision
from app.services import approvals, queries

router = APIRouter(prefix="/api", tags=["approvals"])
DB = Annotated[Session, Depends(get_session)]
IdemKey = Annotated[str, Depends(require_idempotency_key)]
Status = Literal["PENDING_APPROVAL", "RESERVED", "REJECTED"]


@router.get("/part-requests")
def list_part_requests(
    _: AnyUser, db: DB, status: Status | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[dict]:
    return queries.list_part_requests(db, status, limit)


@router.get("/part-requests/{request_id}")
def get_part_request(_: AnyUser, db: DB, request_id: str) -> dict:
    return queries.get_part_request(db, request_id)


@router.post("/approvals/{request_id}/decision")
def decide(actor: Supervisor, key: IdemKey, request_id: str, body: ApprovalDecision) -> JSONResponse:
    return run_idempotent(
        key=key,
        actor=actor,
        endpoint=f"POST /api/approvals/{request_id}/decision",
        payload=body,
        handler=lambda s: (200, approvals.decide(s, actor, request_id, body)),
    ).to_response()
