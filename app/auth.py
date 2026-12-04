"""Prototype header auth: X-User-Id + X-User-Role, verified against the users table.

Demo-only: headers are trivially spoofable. Replace with real identity before production.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header

from app.db import SessionLocal
from app.errors import ServiceError
from app.models import User

ROLES = ("technician", "supervisor")


@dataclass(frozen=True)
class Actor:
    id: str
    role: str


def get_actor(
    x_user_id: Annotated[str | None, Header()] = None,
    x_user_role: Annotated[str | None, Header()] = None,
) -> Actor:
    if not x_user_id or not x_user_role:
        raise ServiceError(401, "missing_identity", "X-User-Id and X-User-Role headers are required")
    if x_user_role not in ROLES:
        raise ServiceError(403, "invalid_role", f"Unknown role '{x_user_role}'")
    with SessionLocal() as session:
        user = session.get(User, x_user_id)
    if user is None or user.role != x_user_role:
        raise ServiceError(403, "identity_mismatch", "User id and role do not match a known user")
    return Actor(id=user.id, role=user.role)


def require_role(*roles: str) -> Callable[[Actor], Actor]:
    def _dep(actor: Annotated[Actor, Depends(get_actor)]) -> Actor:
        if actor.role not in roles:
            raise ServiceError(403, "forbidden", f"Role '{actor.role}' may not perform this action")
        return actor

    return _dep


AnyUser = Annotated[Actor, Depends(get_actor)]
Technician = Annotated[Actor, Depends(require_role("technician"))]
Supervisor = Annotated[Actor, Depends(require_role("supervisor"))]
