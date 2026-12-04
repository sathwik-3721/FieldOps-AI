"""ORM models.

Schema = plan.md §4 with the plan-v2 C.2 changes:
  * `visits` groups one technician report (photo, verification, work order, part request).
    Its id is the client-generated visit UUID and is the basis for idempotency.
  * `photos` is separate from `fault_verifications` (upload, then verify).
  * `idempotency_records` replaces per-table idempotency_key columns and stores the
    original response so replays return it verbatim.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

ID = String(64)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _updated() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('technician', 'supervisor')", name="ck_users_role"),)

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = _created()


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    site_id: Mapped[str] = mapped_column(ID, ForeignKey("sites.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint("stock_qty >= 0", name="ck_inventory_stock_nonneg"),
        CheckConstraint("reserved_qty >= 0", name="ck_inventory_reserved_nonneg"),
        CheckConstraint("reserved_qty <= stock_qty", name="ck_inventory_reserved_le_stock"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    stock_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    requires_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    approval_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")


class Visit(Base):
    __tablename__ = "visits"

    id: Mapped[str] = mapped_column(ID, primary_key=True)  # client-generated UUID
    technician_id: Mapped[str] = mapped_column(ID, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _created()


class Photo(Base):
    __tablename__ = "photos"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    visit_id: Mapped[str] = mapped_column(ID, ForeignKey("visits.id"), nullable=False, index=True)
    data_url: Mapped[str] = mapped_column(Text, nullable=False)  # compressed JPEG data URL
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = _created()


class WorkOrder(Base):
    __tablename__ = "work_orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'AWAITING_APPROVAL', 'PARTS_RESERVED', 'IN_PROGRESS', 'COMPLETED', 'REJECTED')",
            name="ck_work_orders_status",
        ),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    visit_id: Mapped[str] = mapped_column(ID, ForeignKey("visits.id"), nullable=False, unique=True)
    site_id: Mapped[str] = mapped_column(ID, ForeignKey("sites.id"), nullable=False)
    asset_id: Mapped[str] = mapped_column(ID, ForeignKey("assets.id"), nullable=False)
    technician_id: Mapped[str] = mapped_column(ID, ForeignKey("users.id"), nullable=False)
    fault_summary: Mapped[str] = mapped_column(Text, nullable=False)
    work_performed: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class FaultVerification(Base):
    __tablename__ = "fault_verifications"
    __table_args__ = (
        CheckConstraint(
            "voice_visual_match IN ('MATCH', 'MISMATCH', 'INCONCLUSIVE')", name="ck_fv_match"
        ),
        CheckConstraint("severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')", name="ck_fv_severity"),
        CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_fv_confidence"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    visit_id: Mapped[str] = mapped_column(ID, ForeignKey("visits.id"), nullable=False, index=True)
    photo_id: Mapped[str] = mapped_column(ID, ForeignKey("photos.id"), nullable=False)
    technician_id: Mapped[str] = mapped_column(ID, ForeignKey("users.id"), nullable=False)
    spoken_claim: Mapped[str] = mapped_column(Text, nullable=False)
    visual_observation: Mapped[str] = mapped_column(Text, nullable=False)
    voice_visual_match: Mapped[str] = mapped_column(String(24), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = _created()


class PartRequest(Base):
    __tablename__ = "part_requests"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_part_requests_qty_pos"),
        CheckConstraint(
            "status IN ('PENDING_APPROVAL', 'RESERVED', 'REJECTED')", name="ck_part_requests_status"
        ),
        Index("idx_part_requests_status", "status"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    work_order_id: Mapped[str] = mapped_column(ID, ForeignKey("work_orders.id"), nullable=False)
    item_id: Mapped[str] = mapped_column(ID, ForeignKey("inventory_items.id"), nullable=False)
    verification_id: Mapped[str | None] = mapped_column(ID, ForeignKey("fault_verifications.id"))
    requested_by: Mapped[str] = mapped_column(ID, ForeignKey("users.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    escalation_reason: Mapped[str | None] = mapped_column(Text)
    decision_by: Mapped[str | None] = mapped_column(ID, ForeignKey("users.id"))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    actor_id: Mapped[str] = mapped_column(ID, nullable=False)
    endpoint: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _created()


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("idx_audit_created_at", "created_at"),)

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    actor_id: Mapped[str] = mapped_column(ID, nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(ID, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at: Mapped[datetime] = _created()


class SessionTelemetry(Base):
    __tablename__ = "session_telemetry"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    session_id: Mapped[str] = mapped_column(ID, nullable=False, index=True)
    audio_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    text_image_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), nullable=False, default=Decimal(0), server_default="0"
    )
    created_at: Mapped[datetime] = _created()
