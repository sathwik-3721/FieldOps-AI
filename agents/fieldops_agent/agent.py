"""FieldOps ADK agent (text/audio-clip turns) and its Gemini Live twin.

ADK discovers `root_agent` here. Run from the repo root:
    adk run agents/fieldops_agent
    adk web --no-reload agents
In `adk web`/`adk run` there is no server-provided session, so the instruction provider seeds a demo
technician session (tech-01 + a fresh visit id) on first use. The FastAPI runtime sets these itself.
"""

import uuid

from google.adk.agents import LlmAgent
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.models import Gemini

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


def build_agent(model: str | Gemini) -> LlmAgent:
    """Same tools, prompt and write gate for every transport; only the model differs."""
    return LlmAgent(
        name="fieldops_agent",
        model=model,
        description="Turns spoken field-maintenance reports into verified work orders and part requests.",
        instruction=_instruction,
        tools=t.ALL_TOOLS,
        before_agent_callback=_seed_dev_session,
        before_tool_callback=write_gate,
    )


root_agent = build_agent(settings.gemini_model)

# Native-audio Live models are served from a regional endpoint, while text models on this project are
# only on `global`, so the live agent pins its own client location.
live_agent = build_agent(
    Gemini(model=settings.gemini_live_model, client_kwargs={"location": settings.gemini_live_location})
)
