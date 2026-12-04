"""Backend guardrails (plan.md §9.1, adapted to plan-v2's /api/visits design)."""

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import AuditLog, PartRequest, WorkOrder
from app.schemas import VisionVerdict
from tests.conftest import PNG_B64, SUP, TECH, key, new_visit_id, stock


def visit_body(visit_id: str, item_id: str | None = None, qty: int = 2, **extra) -> dict:
    body = {
        "visit_id": visit_id,
        "site_id": "site-a",
        "asset_id": "asset-a1",
        "fault_summary": "Bearing noise and overheating",
    }
    if item_id:
        body["part"] = {"item_id": item_id, "quantity": qty}
    return {**body, **extra}


def submit(client, body, idem: str | None = None):
    return client.post("/api/visits", json=body, headers={**TECH, "Idempotency-Key": idem or key()})


def attach_photo_and_verify(client, visit_id: str) -> dict:
    r = client.post(
        "/api/photos",
        json={"visit_id": visit_id, "image_base64": PNG_B64, "mime_type": "image/png"},
        headers={**TECH, "Idempotency-Key": key()},
    )
    assert r.status_code == 201, r.text
    r = client.post(
        "/api/vision/verify-fault",
        json={
            "visit_id": visit_id,
            "photo_id": r.json()["photo_id"],
            "spoken_asset": "Conveyor motor",
            "spoken_fault": "worn part",
            "spoken_part": "M8 Bolt",
        },
        headers={**TECH, "Idempotency-Key": key()},
    )
    assert r.status_code == 201, r.text
    return r.json()


def count(model) -> int:
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(model))


def pending_request_id(client, item_id: str = "item-bearing") -> str:
    r = submit(client, visit_body(new_visit_id(), item_id))
    assert r.status_code == 201, r.text
    assert r.json()["part_request"]["status"] == "PENDING_APPROVAL"
    return r.json()["part_request"]["part_request_id"]


# 1
def test_missing_required_fields_returns_422(client):
    r = submit(client, {"visit_id": new_visit_id(), "asset_id": "asset-a1", "part": {"item_id": "item-bolt"}})
    assert r.status_code == 422
    assert count(WorkOrder) == 0 and count(PartRequest) == 0
    assert stock("item-bolt") == (50, 0)


# 2
def test_technician_cannot_approve_returns_403(client):
    request_id = pending_request_id(client)
    r = client.post(
        f"/api/approvals/{request_id}/decision",
        json={"decision": "APPROVE"},
        headers={**TECH, "Idempotency-Key": key()},
    )
    assert r.status_code == 403
    assert stock("item-bearing") == (8, 0)


# 3
def test_controlled_part_creates_pending_without_decrementing_stock(client):
    r = submit(client, visit_body(new_visit_id(), "item-bearing", 2))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["work_order_status"] == "AWAITING_APPROVAL"
    assert body["part_request"]["status"] == "PENDING_APPROVAL"
    assert stock("item-bearing") == (8, 0)


# 4
def test_supervisor_approve_atomically_reserves_stock_and_logs_audit(client):
    request_id = pending_request_id(client)
    r = client.post(
        f"/api/approvals/{request_id}/decision",
        json={"decision": "APPROVE", "note": "ok"},
        headers={**SUP, "Idempotency-Key": key()},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RESERVED"
    assert r.json()["work_order_status"] == "PARTS_RESERVED"
    assert stock("item-bearing") == (8, 2)
    with SessionLocal() as s:
        entry = s.scalars(select(AuditLog).where(AuditLog.action == "PART_REQUEST_APPROVED")).one()
        assert entry.entity_id == request_id and entry.actor_id == "sup-01"
        assert entry.id == r.json()["audit_ref"]


# 5
def test_supervisor_reject_leaves_stock_unchanged(client):
    request_id = pending_request_id(client)
    r = client.post(
        f"/api/approvals/{request_id}/decision",
        json={"decision": "REJECT", "note": "use refurbished"},
        headers={**SUP, "Idempotency-Key": key()},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "REJECTED"
    assert stock("item-bearing") == (8, 0)


# 6
def test_auto_approved_part_reserves_immediately(client):
    r = submit(client, visit_body(new_visit_id(), "item-bolt", 2))
    assert r.status_code == 201, r.text
    assert r.json()["part_request"]["status"] == "RESERVED"
    assert r.json()["work_order_status"] == "PARTS_RESERVED"
    assert stock("item-bolt") == (50, 2)


# 7
def test_insufficient_stock_returns_409_and_blocks_reservation(client):
    r = submit(client, visit_body(new_visit_id(), "item-seal", 5))
    assert r.status_code == 409
    assert r.json()["code"] == "insufficient_stock"
    assert stock("item-seal") == (1, 0)
    assert count(WorkOrder) == 0  # whole visit rolled back


# 8
def test_idempotency_key_prevents_double_reservation(client):
    body, idem = visit_body(new_visit_id(), "item-bolt", 2), key()
    first = submit(client, body, idem)
    second = submit(client, body, idem)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.headers["X-Idempotent-Replay"] == "true"
    assert second.json() == first.json()
    assert stock("item-bolt") == (50, 2)
    assert count(WorkOrder) == 1 and count(PartRequest) == 1


# 9
def test_audit_log_records_every_mutation(client, fake_vision):
    vid = new_visit_id()
    attach_photo_and_verify(client, vid)  # PHOTO_UPLOADED, VISUAL_FAULT_VERIFIED
    r = submit(client, visit_body(vid, "item-bearing", 1))  # WORK_ORDER_CREATED, PART_REQUEST_PENDING_APPROVAL
    request_id = r.json()["part_request"]["part_request_id"]
    client.post(
        f"/api/approvals/{request_id}/decision",
        json={"decision": "APPROVE"},
        headers={**SUP, "Idempotency-Key": key()},
    )  # PART_REQUEST_APPROVED
    with SessionLocal() as s:
        actions = set(s.scalars(select(AuditLog.action)).all())
    assert actions >= {
        "PHOTO_UPLOADED",
        "VISUAL_FAULT_VERIFIED",
        "WORK_ORDER_CREATED",
        "PART_REQUEST_PENDING_APPROVAL",
        "PART_REQUEST_APPROVED",
    }
    # failed attempts write nothing
    before = count(AuditLog)
    submit(client, visit_body(new_visit_id(), "item-seal", 5))
    assert count(AuditLog) == before


# 10
def test_visual_mismatch_forces_approval_on_standard_part(client, fake_vision):
    fake_vision.verdict = VisionVerdict(
        voice_visual_match="MISMATCH", severity="MEDIUM", confidence=0.85,
        visual_observation="Photo shows a frayed drive belt, not bolts.",
    )
    vid = new_visit_id()
    ver = attach_photo_and_verify(client, vid)
    assert ver["escalate_approval"] is True
    r = submit(client, visit_body(vid, "item-bolt", 2, verification_id=ver["verification_id"]))
    assert r.status_code == 201, r.text
    pr = r.json()["part_request"]
    assert pr["status"] == "PENDING_APPROVAL"
    assert "frayed drive belt" in pr["escalation_reason"]
    assert stock("item-bolt") == (50, 0)
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).where(AuditLog.action == "VISUAL_MISMATCH_ESCALATED")) == 1


# 11
def test_offline_batch_sync_is_idempotent_on_replay(client, fake_vision):
    vid = new_visit_id()
    photo = client.post(
        "/api/photos",
        json={"visit_id": vid, "image_base64": PNG_B64, "mime_type": "image/png"},
        headers={**TECH, "Idempotency-Key": key()},
    ).json()
    items = [
        {"idempotency_key": key(), "visit": visit_body(vid, "item-bolt", 2), "photo_id": photo["photo_id"]},
        {"idempotency_key": key(), "visit": visit_body(new_visit_id(), "item-filter", 1)},
    ]
    first = client.post("/api/sync/batch", json={"items": items}, headers={**TECH, "Idempotency-Key": key()})
    assert first.status_code == 200, first.text
    assert [r["outcome"] for r in first.json()["results"]] == ["created", "created"]

    again = client.post("/api/sync/batch", json={"items": items}, headers={**TECH, "Idempotency-Key": key()})
    assert [r["outcome"] for r in again.json()["results"]] == ["replayed", "replayed"]
    assert again.json()["results"][0]["body"] == first.json()["results"][0]["body"]

    assert fake_vision.calls == 1  # photo verified once, not on replay
    assert stock("item-bolt") == (50, 2) and stock("item-filter") == (12, 1)
    assert count(WorkOrder) == 2 and count(PartRequest) == 2


# 12
def test_replay_with_different_payload_returns_422(client):
    idem = key()
    assert submit(client, visit_body(new_visit_id(), "item-bolt", 2), idem).status_code == 201
    r = submit(client, visit_body(new_visit_id(), "item-bolt", 3), idem)
    assert r.status_code == 422
    assert r.json()["code"] == "idempotency_key_reused"
    assert stock("item-bolt") == (50, 2)


# 13
def test_mismatch_escalates_even_without_verification_id_arg(client, fake_vision):
    fake_vision.verdict = VisionVerdict(
        voice_visual_match="MISMATCH", severity="LOW", confidence=0.95,
        visual_observation="Photo shows an air filter.",
    )
    vid = new_visit_id()
    attach_photo_and_verify(client, vid)
    r = submit(client, visit_body(vid, "item-bolt", 2))  # caller "forgets" verification_id
    assert r.status_code == 201, r.text
    assert r.json()["part_request"]["status"] == "PENDING_APPROVAL"
    assert stock("item-bolt") == (50, 0)


# ---- additional guardrails ----


def test_spoofed_identity_returns_403(client):
    r = client.get("/api/inventory", headers={"X-User-Id": "tech-01", "X-User-Role": "supervisor"})
    assert r.status_code == 403
    assert client.get("/api/inventory").status_code == 401


def test_missing_idempotency_key_returns_400(client):
    r = client.post("/api/visits", json=visit_body(new_visit_id(), "item-bolt"), headers=TECH)
    assert r.status_code == 400
    assert count(WorkOrder) == 0


def test_inconclusive_low_confidence_photo_escalates(client, fake_vision):
    fake_vision.verdict = VisionVerdict(
        voice_visual_match="INCONCLUSIVE", severity="LOW", confidence=0.3, visual_observation="Too dark."
    )
    vid = new_visit_id()
    attach_photo_and_verify(client, vid)
    r = submit(client, visit_body(vid, "item-bolt", 2))
    assert r.json()["part_request"]["status"] == "PENDING_APPROVAL"


def test_approve_rechecks_stock(client):
    """Two pending requests for 5 of 8 bearings: the second approval must fail with 409."""
    first, second = pending_request_id(client), None
    r = submit(client, visit_body(new_visit_id(), "item-bearing", 5))
    second = r.json()["part_request"]["part_request_id"]
    r1 = client.post(f"/api/approvals/{second}/decision", json={"decision": "APPROVE"},
                     headers={**SUP, "Idempotency-Key": key()})
    assert r1.status_code == 200
    # bearing: 8 stock, 5 reserved -> 3 left; first request wants 2 -> ok
    r2 = client.post(f"/api/approvals/{first}/decision", json={"decision": "APPROVE"},
                     headers={**SUP, "Idempotency-Key": key()})
    assert r2.status_code == 200
    assert stock("item-bearing") == (8, 7)
    r3 = submit(client, visit_body(new_visit_id(), "item-bearing", 2))
    assert r3.status_code == 409  # only 1 available now


def test_resolve_and_inventory_check(client):
    r = client.get("/api/assets/resolve", params={"site": "plant a", "asset": "conveyor motor"}, headers=TECH)
    assert r.json()["matched"] is True and r.json()["asset_id"] == "asset-a1"
    r = client.get("/api/assets/resolve", params={"site": "Plant C", "asset": "x"}, headers=TECH)
    assert r.json()["matched"] is False and r.json()["candidates"]
    r = client.get("/api/inventory/check", params={"part": "bearings", "quantity": 2}, headers=TECH)
    body = r.json()
    assert body["item_id"] == "item-bearing" and body["in_stock"] and body["approval_required"]
    r = client.get("/api/inventory/check", params={"part": "hydraulic seal", "quantity": 5}, headers=TECH)
    assert r.json()["in_stock"] is False and r.json()["available_qty"] == 1
