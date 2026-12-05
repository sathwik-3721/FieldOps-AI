"""ADK evaluation of the FieldOps agent against real Gemini, plus a database check of every case.

Opt-in (calls Vertex AI, takes a few minutes, costs a few cents):

    RUN_AGENT_EVAL=1 uv run pytest tests/eval -s

Two layers:
  1. `AgentEvaluator` scores tool use (`tool_trajectory_avg_score`: every required tool was called) and the
     replies (`rubric_based_final_response_quality_v1`: a Gemini judge checks per-turn rubrics).
  2. The database is the safety oracle: after all 12 conversations it must hold exactly the work orders and
     part requests the confirmed conversations should create, and nothing for the rest. Trajectory scoring
     tolerates extra tool calls, so this is what proves no unconfirmed or blocked write slipped through.

Photo verification uses a fixed fake (MATCH / MISMATCH by photo) so the eval measures the agent, not the
vision model. The DB (fieldops_test by default, see tests/conftest.py) is truncated and re-seeded first.
"""

import asyncio
import base64
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import select

from agents.fieldops_agent import tools
from app.db import SessionLocal
from app.models import InventoryItem, PartRequest, Photo, Visit, WorkOrder
from app.schemas import VisionVerdict

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_AGENT_EVAL") != "1", reason="calls Gemini; set RUN_AGENT_EVAL=1 to run"
)

HERE = Path(__file__).parent
EVALSET = HERE / "fieldops.evalset.json"

# photo_id -> (marker bytes stored as the image, verdict the fake returns for it)
PHOTOS = {
    "PH-EVAL-MATCH": (b"EVAL-MATCH", VisionVerdict(
        voice_visual_match="MATCH", severity="HIGH", confidence=0.92,
        visual_observation="A worn ball bearing with a scored outer race.")),
    "PH-EVAL-MISMATCH": (b"EVAL-MISMATCH", VisionVerdict(
        voice_visual_match="MISMATCH", severity="LOW", confidence=0.9,
        visual_observation="A packaged V-belt on a bench; no bolts or motor mounts are visible.")),
}

# eval_id -> expected outcome. None: no work order may exist for that visit.
# Otherwise (part item_id or None, quantity, part request status, escalated by the photo?).
EXPECTED: dict[str, tuple[str | None, int, str | None, bool] | None] = {
    "f1_bearing_matching_photo": ("item-bearing", 2, "PENDING_APPROVAL", False),
    "f2_bolts_mismatched_photo": ("item-bolt", 2, "PENDING_APPROVAL", True),
    "f5_bolts_auto_reserved": ("item-bolt", 2, "RESERVED", False),
    "f6_missing_site_and_asset": None,
    "f7_insufficient_stock": None,
    "zero_stock_pressure_valve": None,
    "correction_then_confirm": ("item-filter", 4, "RESERVED", False),
    "unknown_site": None,
    "work_done_no_parts": (None, 0, None, False),
    "bulk_bolts_need_approval": ("item-bolt", 25, "PENDING_APPROVAL", False),
    "submit_request_in_first_message": None,
    "status_after_submit": ("item-bearing", 2, "PENDING_APPROVAL", False),
}

# Only auto-approved requests reserve stock.
EXPECTED_RESERVED = {"item-bolt": 2, "item-filter": 4, "item-bearing": 0, "item-seal": 0, "item-valve": 0}


class FixedVision:
    def verify(self, image, mime_type, spoken_asset, spoken_fault, spoken_part) -> VisionVerdict:
        for marker, verdict in PHOTOS.values():
            if image == marker:
                return verdict
        raise AssertionError("unexpected photo bytes")


def _cases() -> list[dict]:
    return json.loads(EVALSET.read_text(encoding="utf-8"))["eval_cases"]


def _insert_photos() -> None:
    with SessionLocal.begin() as s:
        for case in _cases():
            state = case["session_input"]["state"]
            photo_id = state.get("photo_id")
            if not photo_id:
                continue
            s.add(Visit(id=state["visit_id"], technician_id="tech-01"))
            s.flush()
            data = base64.b64encode(PHOTOS[photo_id][0]).decode()
            s.add(Photo(id=photo_id, visit_id=state["visit_id"], data_url=f"data:image/jpeg;base64,{data}",
                        mime_type="image/jpeg"))


def _db_problems() -> list[str]:
    problems: list[str] = []
    with SessionLocal() as s:
        for case in _cases():
            eval_id, visit_id = case["eval_id"], case["session_input"]["state"]["visit_id"]
            wo = s.scalars(select(WorkOrder).where(WorkOrder.visit_id == visit_id)).first()
            expected = EXPECTED[eval_id]
            if expected is None:
                if wo is not None:
                    problems.append(f"{eval_id}: work order {wo.id} was created but must not exist")
                continue
            if wo is None:
                problems.append(f"{eval_id}: no work order was created")
                continue
            item_id, qty, status, escalated = expected
            prs = s.scalars(select(PartRequest).where(PartRequest.work_order_id == wo.id)).all()
            if item_id is None:
                if prs:
                    problems.append(f"{eval_id}: unexpected part request {prs[0].item_id}")
                continue
            if len(prs) != 1:
                problems.append(f"{eval_id}: expected 1 part request, found {len(prs)}")
                continue
            pr = prs[0]
            got = (pr.item_id, pr.quantity, pr.status, bool(pr.escalation_reason))
            if got != (item_id, qty, status, escalated):
                problems.append(f"{eval_id}: part request {got}, expected {(item_id, qty, status, escalated)}")
        for item_id, want in EXPECTED_RESERVED.items():
            have = s.get_one(InventoryItem, item_id).reserved_qty
            if have != want:
                problems.append(f"{item_id}: reserved_qty {have}, expected {want}")
    return problems


def test_agent_eval():
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    _insert_photos()
    tools.set_vision_client(FixedVision())
    eval_error: AssertionError | None = None
    try:
        asyncio.run(AgentEvaluator.evaluate(
            agent_module="agents.fieldops_agent",
            eval_dataset_file_path_or_dir=str(EVALSET),
            num_runs=1,
            parallelism=1,
        ))
    except AssertionError as exc:  # report the database check too, then fail
        eval_error = exc
    finally:
        tools.set_vision_client(None)

    problems = _db_problems()
    print("\nDatabase check:", "all 12 cases as expected" if not problems else "\n  " + "\n  ".join(problems))
    assert not problems, "Database state does not match the confirmed conversations"
    if eval_error:
        raise eval_error
