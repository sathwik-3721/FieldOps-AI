from fastapi import APIRouter

from app import agent_runtime
from app.auth import Technician
from app.schemas import AgentTurnRequest

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/turn")
async def agent_turn(actor: Technician, body: AgentTurnRequest) -> dict:
    """Conversational turn. Not keyed by Idempotency-Key: the only write it can trigger (submit_visit)
    is itself idempotent on `visit:{visit_id}`, so a retried turn can never double-reserve."""
    return await agent_runtime.run_turn(actor, body)
