"""Request/response contracts. Frozen after Phase 1: the frontend and agent tools code against these."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Match = Literal["MATCH", "MISMATCH", "INCONCLUSIVE"]
Severity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
AllowedMime = Literal["image/jpeg", "image/png", "image/webp"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------- Photos & visual verification ----------


class PhotoUpload(StrictModel):
    visit_id: str = Field(min_length=8, max_length=64)
    image_base64: str = Field(min_length=1)
    mime_type: AllowedMime = "image/jpeg"


class VerifyFaultRequest(StrictModel):
    visit_id: str = Field(min_length=8, max_length=64)
    photo_id: str = Field(min_length=1, max_length=64)
    spoken_asset: str = Field(min_length=1, max_length=160)
    spoken_fault: str = Field(min_length=1, max_length=1000)
    spoken_part: str | None = Field(default=None, max_length=160)


class VisionVerdict(BaseModel):
    """Structured output requested from Gemini Vision."""

    voice_visual_match: Match
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    visual_observation: str


# ---------- Visits (work order + optional part request, one transaction) ----------


class PartLine(StrictModel):
    item_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0, le=1000)


class VisitSubmission(StrictModel):
    visit_id: str = Field(min_length=8, max_length=64)
    site_id: str = Field(min_length=1, max_length=64)
    asset_id: str = Field(min_length=1, max_length=64)
    fault_summary: str = Field(min_length=3, max_length=2000)
    work_performed: str = Field(default="", max_length=2000)
    part: PartLine | None = None
    # Optional hint only. The server always links the visit's own verification itself.
    verification_id: str | None = Field(default=None, max_length=64)


# ---------- Approvals ----------


class ApprovalDecision(StrictModel):
    decision: Literal["APPROVE", "REJECT"]
    note: str = Field(default="", max_length=1000)


# ---------- Agent turns ----------

AudioMime = Literal[
    "audio/wav", "audio/x-wav", "audio/mp3", "audio/mpeg", "audio/aac", "audio/ogg", "audio/flac", "audio/webm"
]


class AgentTurnRequest(StrictModel):
    """One technician turn: text and/or a push-to-talk clip, optionally a newly attached photo
    (uploaded first via POST /api/photos) or a UI confirmation of the read-back."""

    session_id: str = Field(min_length=8, max_length=64)
    visit_id: str = Field(min_length=8, max_length=64)
    message: str | None = Field(default=None, max_length=2000)
    audio_base64: str | None = None
    audio_mime_type: AudioMime | None = None
    photo_id: str | None = Field(default=None, max_length=64)
    confirm: bool = False


# ---------- Offline sync ----------


class SyncItem(StrictModel):
    idempotency_key: str = Field(min_length=1, max_length=128)
    visit: VisitSubmission
    photo_id: str | None = Field(default=None, max_length=64)
    spoken_asset: str | None = Field(default=None, max_length=160)
    spoken_fault: str | None = Field(default=None, max_length=1000)
    spoken_part: str | None = Field(default=None, max_length=160)


class SyncBatchRequest(StrictModel):
    items: list[SyncItem] = Field(min_length=1, max_length=50)


SyncOutcome = Literal["created", "replayed", "conflict", "invalid", "error"]


class SyncItemResult(BaseModel):
    idempotency_key: str
    visit_id: str
    outcome: SyncOutcome
    status_code: int
    body: dict
