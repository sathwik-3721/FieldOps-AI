"""FieldOps ADK agent.

ADK discovers `root_agent` here. Run from the repo root:
    adk run agents/fieldops_agent
    adk web --no-reload agents
In `adk web`/`adk run` there is no server-provided session, so the instruction provider seeds a demo
technician session (tech-01 + a fresh visit id) on first use. The FastAPI runtime sets these itself.
"""

import uuid

from google.adk.agents import LlmAgent
from google.adk.agents.readonly_context import ReadonlyContext

from app.config import settings  # also loads the repo-root .env into os.environ

from . import tools as t
from .callbacks import write_gate
from .prompts import build_instruction


def _instruction(ctx: ReadonlyContext) -> str:
    return build_instruction(photo_attached=bool(ctx.state.get(t.PHOTO_ID)))


def _seed_dev_session(callback_context) -> None:
    """For adk web/run only: give the session a technician identity and visit if the server didn't."""
    state = callback_context.state
    if not state.get(t.USER_ID):
        state[t.USER_ID] = "tech-01"
        state[t.USER_ROLE] = "technician"
    if not state.get(t.VISIT_ID):
        state[t.VISIT_ID] = str(uuid.uuid4())


root_agent = LlmAgent(
    name="fieldops_agent",
    model=settings.gemini_model,
    description="Turns spoken field-maintenance reports into verified work orders and part requests.",
    instruction=_instruction,
    tools=t.ALL_TOOLS,
    before_agent_callback=_seed_dev_session,
    before_tool_callback=write_gate,
)
