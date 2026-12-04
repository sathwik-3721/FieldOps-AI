"""Guardrail tests run against a real Postgres database (default: local `fieldops_test`).

Override with TEST_DATABASE_URL. The DB is truncated and re-seeded before every test.
"""

import os
import uuid

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://fieldops:fieldops@localhost:5432/fieldops_test"
)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import Base, SessionLocal, engine, init_db
from app.main import app
from app.models import InventoryItem
from app.schemas import VisionVerdict
from app.seed import seed
from app.services.vision import get_vision_client

TECH = {"X-User-Id": "tech-01", "X-User-Role": "technician"}
SUP = {"X-User-Id": "sup-01", "X-User-Role": "supervisor"}
# 1x1 transparent PNG
PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


class FakeVision:
    """Deterministic stand-in for Gemini Vision; tests set `.verdict`."""

    def __init__(self) -> None:
        self.calls = 0
        self.verdict = VisionVerdict(
            voice_visual_match="MATCH", severity="HIGH", confidence=0.9, visual_observation="Worn bearing race."
        )

    def verify(self, image, mime_type, spoken_asset, spoken_fault, spoken_part) -> VisionVerdict:
        self.calls += 1
        return self.verdict


@pytest.fixture(scope="session", autouse=True)
def _schema():
    init_db()
    yield


@pytest.fixture(autouse=True)
def _clean_db():
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    seed()
    yield


@pytest.fixture
def fake_vision():
    fake = FakeVision()
    app.dependency_overrides[get_vision_client] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_vision_client, None)


@pytest.fixture
def client(fake_vision):
    with TestClient(app) as c:
        yield c


def key() -> str:
    return str(uuid.uuid4())


def new_visit_id() -> str:
    return str(uuid.uuid4())


def stock(item_id: str) -> tuple[int, int]:
    """(stock_qty, reserved_qty) read straight from the DB."""
    with SessionLocal() as s:
        item = s.get_one(InventoryItem, item_id)
        return item.stock_qty, item.reserved_qty
