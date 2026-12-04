"""Deterministic, idempotent seed data (plan.md §4.2). Run: `python -m app.seed`.

Tests and demo flows depend on these exact ids and quantities.
"""

from sqlalchemy.dialects.postgresql import insert

from app.db import SessionLocal, init_db
from app.models import Asset, InventoryItem, Site, User

USERS = [
    {"id": "tech-01", "name": "Sathwik", "role": "technician"},
    {"id": "sup-01", "name": "Anita Rao", "role": "supervisor"},
]

SITES = [
    {"id": "site-a", "name": "Plant A"},
    {"id": "site-b", "name": "Plant B"},
]

ASSETS = [
    {"id": "asset-a1", "site_id": "site-a", "code": "CM-101", "name": "Conveyor motor"},
    {"id": "asset-a2", "site_id": "site-a", "code": "HP-204", "name": "Hydraulic pump"},
    {"id": "asset-b1", "site_id": "site-b", "code": "AC-301", "name": "Air compressor"},
    {"id": "asset-b2", "site_id": "site-b", "code": "CG-402", "name": "Cooling fan"},
]

INVENTORY = [
    {"id": "item-bearing", "sku": "SKU-BRG-01", "name": "Bearing", "stock_qty": 8,
     "requires_approval": True, "approval_threshold": 1},
    {"id": "item-belt", "sku": "SKU-BLT-02", "name": "Drive belt", "stock_qty": 5,
     "requires_approval": True, "approval_threshold": 2},
    {"id": "item-bolt", "sku": "SKU-BOL-03", "name": "M8 Bolt", "stock_qty": 50,
     "requires_approval": False, "approval_threshold": 20},
    {"id": "item-filter", "sku": "SKU-FLT-04", "name": "Air filter", "stock_qty": 12,
     "requires_approval": False, "approval_threshold": 5},
    # insufficient-stock demo
    {"id": "item-seal", "sku": "SKU-SEL-05", "name": "Hydraulic seal", "stock_qty": 1,
     "requires_approval": False, "approval_threshold": 5},
    # zero-stock demo
    {"id": "item-valve", "sku": "SKU-VLV-06", "name": "Pressure valve", "stock_qty": 0,
     "requires_approval": True, "approval_threshold": 1},
]


def seed() -> dict[str, int]:
    """Insert seed rows with ON CONFLICT DO NOTHING. Returns rows inserted per table."""
    init_db()
    inserted: dict[str, int] = {}
    with SessionLocal.begin() as session:
        for model, rows in ((User, USERS), (Site, SITES), (Asset, ASSETS), (InventoryItem, INVENTORY)):
            stmt = insert(model).values(rows).on_conflict_do_nothing().returning(*model.__table__.primary_key)
            inserted[model.__tablename__] = len(session.execute(stmt).all())
    return inserted


if __name__ == "__main__":
    counts = seed()
    print("Seed complete. Rows inserted:", ", ".join(f"{t}={n}" for t, n in counts.items()))
