from typing import Any

from sqlalchemy.orm import Session

from app.auth import Actor
from app.ids import new_id
from app.models import AuditLog


def record(
    session: Session,
    actor: Actor,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    status: str,
    payload: dict[str, Any] | None = None,
) -> str:
    """Write an audit row in the caller's transaction and return its reference id."""
    audit_id = new_id("AUD")
    session.add(
        AuditLog(
            id=audit_id,
            actor_id=actor.id,
            actor_role=actor.role,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            status=status,
            payload_json=payload or {},
        )
    )
    return audit_id
