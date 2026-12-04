"""Visual fault verification: does the photo support the spoken asset/fault/part claim?

`VisionClient` is an interface so tests (and offline dev) can inject a fake.
The Gemini implementation is exercised end-to-end in Phase 2.
"""

from functools import lru_cache
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Actor
from app.config import settings
from app.errors import ServiceError
from app.ids import new_id
from app.models import FaultVerification
from app.schemas import VerifyFaultRequest, VisionVerdict
from app.services import audit, photos

LOW_CONFIDENCE = 0.6

PROMPT = """You verify field-maintenance evidence. A technician made this spoken report:
- Asset: {asset}
- Fault: {fault}
- Part requested: {part}

Look ONLY at the photo. Many faults (noise, heat, vibration) cannot be seen, so judge only what a
photo can show: is it the reported part/asset, and is anything visible consistent with the report?
- MATCH: the photo shows the reported part or asset (or the part requested for it), and nothing visible
  contradicts the report. Visible wear, scoring, rust or damage strengthens a MATCH but is not required.
- MISMATCH: the photo clearly shows a different kind of part/asset, or a condition that contradicts the report.
- INCONCLUSIVE: blurry, dark, too close/far, or the subject cannot be identified.
Rate severity of any visible damage (LOW/MEDIUM/HIGH/CRITICAL), give confidence 0-1,
and describe what is visible in one factual sentence. Never guess beyond the image."""


class VisionClient(Protocol):
    def verify(
        self, image: bytes, mime_type: str, spoken_asset: str, spoken_fault: str, spoken_part: str | None
    ) -> VisionVerdict: ...


class GeminiVisionClient:
    def __init__(self, model: str):
        from google import genai  # imported lazily so tests never need credentials

        self._client = genai.Client()
        self._model = model

    def verify(
        self, image: bytes, mime_type: str, spoken_asset: str, spoken_fault: str, spoken_part: str | None
    ) -> VisionVerdict:
        from google.genai import types

        prompt = PROMPT.format(asset=spoken_asset, fault=spoken_fault, part=spoken_part or "none")
        try:
            resp = self._client.models.generate_content(
                model=self._model,
                contents=[types.Part.from_bytes(data=image, mime_type=mime_type), prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=VisionVerdict,
                    temperature=0.0,
                    thinking_config=types.ThinkingConfig(thinking_level=settings.vision_thinking_level),
                    media_resolution=settings.vision_media_resolution,
                ),
            )
        except Exception as exc:
            raise ServiceError(502, "vision_unavailable", f"Gemini Vision call failed: {exc}") from exc
        if isinstance(resp.parsed, VisionVerdict):
            return resp.parsed
        return VisionVerdict.model_validate_json(resp.text or "{}")


@lru_cache(maxsize=1)
def _default_client() -> GeminiVisionClient:
    return GeminiVisionClient(settings.gemini_model)


def get_vision_client() -> VisionClient:
    """FastAPI dependency; overridden in tests."""
    return _default_client()


def needs_visual_escalation(match: str, confidence: float) -> bool:
    return match == "MISMATCH" or (match == "INCONCLUSIVE" and confidence < LOW_CONFIDENCE)


def latest_for_visit(session: Session, visit_id: str) -> FaultVerification | None:
    return session.scalars(
        select(FaultVerification)
        .where(FaultVerification.visit_id == visit_id)
        .order_by(FaultVerification.created_at.desc(), FaultVerification.id.desc())
        .limit(1)
    ).first()


def verification_view(v: FaultVerification) -> dict:
    return {
        "verification_id": v.id,
        "photo_id": v.photo_id,
        "voice_visual_match": v.voice_visual_match,
        "severity": v.severity,
        "confidence": v.confidence,
        "visual_observation": v.visual_observation,
        "spoken_claim": v.spoken_claim,
        "escalate_approval": needs_visual_escalation(v.voice_visual_match, v.confidence),
    }


def verify_fault(session: Session, actor: Actor, client: VisionClient, req: VerifyFaultRequest) -> dict:
    visit = photos.ensure_visit(session, actor, req.visit_id)
    photo, image = photos.load_photo(session, req.visit_id, req.photo_id)
    verdict = client.verify(image, photo.mime_type, req.spoken_asset, req.spoken_fault, req.spoken_part)

    v = FaultVerification(
        id=new_id("VER"),
        visit_id=req.visit_id,
        photo_id=photo.id,
        technician_id=visit.technician_id,
        spoken_claim=f"asset={req.spoken_asset}; fault={req.spoken_fault}; part={req.spoken_part or '-'}",
        visual_observation=verdict.visual_observation,
        voice_visual_match=verdict.voice_visual_match,
        severity=verdict.severity,
        confidence=verdict.confidence,
    )
    session.add(v)
    session.flush()
    audit_ref = audit.record(
        session,
        actor,
        action="VISUAL_FAULT_VERIFIED",
        entity_type="fault_verification",
        entity_id=v.id,
        status=v.voice_visual_match,
        payload={"visit_id": req.visit_id, "severity": v.severity, "confidence": v.confidence},
    )
    return {**verification_view(v), "visit_id": req.visit_id, "audit_ref": audit_ref}
