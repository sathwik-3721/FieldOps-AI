"""Audit trail and economics telemetry."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import AnyUser
from app.db import get_session
from app.services import queries, telemetry

router = APIRouter(prefix="/api", tags=["ops"])
DB = Annotated[Session, Depends(get_session)]


@router.get("/audit-logs")
def audit_logs(_: AnyUser, db: DB, limit: Annotated[int, Query(ge=1, le=500)] = 50) -> list[dict]:
    return queries.list_audit(db, limit)


@router.get("/metrics/economics")
def economics(_: AnyUser, db: DB) -> dict:
    return telemetry.economics(db)
