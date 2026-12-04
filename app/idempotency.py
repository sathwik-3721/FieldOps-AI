"""Idempotent execution of mutations.

The business mutation and its idempotency record commit in ONE transaction, so a
replay can never observe a half-applied write:
  * same key + same request hash  -> stored response, replayed=True (HTTP 200 + X-Idempotent-Replay)
  * same key + different request  -> 422
  * concurrent duplicate          -> loser hits the PK on commit, rolls back, then replays
Only successful results are stored; failures (e.g. 409 out of stock) roll back so a
later retry can succeed.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Header
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import Actor
from app.db import SessionLocal
from app.errors import ServiceError
from app.models import IdempotencyRecord

REPLAY_HEADER = "X-Idempotent-Replay"


@dataclass(frozen=True)
class IdempotentResult:
    status_code: int
    body: dict[str, Any]
    replayed: bool

    def to_response(self) -> JSONResponse:
        if self.replayed:
            return JSONResponse(self.body, status_code=200, headers={REPLAY_HEADER: "true"})
        return JSONResponse(self.body, status_code=self.status_code)


def require_idempotency_key(
    idempotency_key: Annotated[str | None, Header()] = None,
) -> str:
    if not idempotency_key or not idempotency_key.strip():
        raise ServiceError(400, "missing_idempotency_key", "Idempotency-Key header is required")
    if len(idempotency_key) > 128:
        raise ServiceError(400, "invalid_idempotency_key", "Idempotency-Key must be at most 128 chars")
    return idempotency_key.strip()


def request_hash(payload: Any) -> str:
    canonical = json.dumps(jsonable_encoder(payload), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _replay(record: IdempotencyRecord, actor: Actor, endpoint: str, digest: str) -> IdempotentResult:
    if record.actor_id != actor.id or record.endpoint != endpoint or record.request_hash != digest:
        raise ServiceError(
            422,
            "idempotency_key_reused",
            "Idempotency-Key was already used for a different request",
        )
    return IdempotentResult(record.status_code, record.response_json, replayed=True)


def run_idempotent(
    *,
    key: str,
    actor: Actor,
    endpoint: str,
    payload: Any,
    handler: Callable[[Session], tuple[int, dict[str, Any]]],
) -> IdempotentResult:
    """Run `handler(session)` once per key. The handler must not commit."""
    digest = request_hash(payload)

    with SessionLocal() as session:
        existing = session.get(IdempotencyRecord, key)
        if existing is not None:
            return _replay(existing, actor, endpoint, digest)

    try:
        with SessionLocal.begin() as session:
            status_code, body = handler(session)
            body = jsonable_encoder(body)
            session.add(
                IdempotencyRecord(
                    key=key,
                    actor_id=actor.id,
                    endpoint=endpoint,
                    request_hash=digest,
                    status_code=status_code,
                    response_json=body,
                )
            )
    except (IntegrityError, ServiceError):
        # A concurrent request with the same key may have committed first (surfacing here as a PK
        # violation or a business conflict such as visit_already_submitted): replay it. Otherwise
        # it's a genuine failure.
        with SessionLocal() as session:
            existing = session.get(IdempotencyRecord, key)
        if existing is not None:
            return _replay(existing, actor, endpoint, digest)
        raise

    return IdempotentResult(status_code, body, replayed=False)
