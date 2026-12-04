"""FieldOps ADK agent (Phase 0 stub).

ADK discovers `root_agent` here. Run from the repo root:
    adk run agents/fieldops_agent
    adk web --no-reload agents
Tools, the write-gate callback and the full instruction arrive in Phase 2.
"""

from google.adk.agents import LlmAgent

from app.config import settings  # also loads the repo-root .env into os.environ

root_agent = LlmAgent(
    name="fieldops_agent",
    model=settings.gemini_model,
    description="Turns spoken field-maintenance reports into validated work orders and part requests.",
    instruction=(
        "You are FieldOps AI, an assistant for field maintenance technicians. "
        "Tools are not connected yet; answer briefly and never claim to have created "
        "work orders or reserved parts."
    ),
)
