"""Token usage recording and live unit economics."""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.ids import new_id
from app.models import SessionTelemetry, WorkOrder

MINUTES_SAVED_PER_VISIT = 6
LABOR_RATE_USD_PER_HOUR = 20


def estimate_cost(audio_tokens: int, text_image_tokens: int, output_tokens: int) -> Decimal:
    per_m = Decimal(1_000_000)
    cost = (
        Decimal(audio_tokens) * Decimal(str(settings.price_audio_in_per_m))
        + Decimal(text_image_tokens) * Decimal(str(settings.price_text_in_per_m))
        + Decimal(output_tokens) * Decimal(str(settings.price_output_per_m))
    ) / per_m
    return cost.quantize(Decimal("0.000001"))


def record_usage(
    session: Session, session_id: str, *, audio_tokens: int = 0, text_image_tokens: int = 0, output_tokens: int = 0
) -> None:
    session.add(
        SessionTelemetry(
            id=new_id("TEL"),
            session_id=session_id,
            audio_input_tokens=audio_tokens,
            text_image_tokens=text_image_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimate_cost(audio_tokens, text_image_tokens, output_tokens),
        )
    )


def economics(session: Session) -> dict:
    row = session.execute(
        select(
            func.count(func.distinct(SessionTelemetry.session_id)),
            func.coalesce(func.sum(SessionTelemetry.audio_input_tokens), 0),
            func.coalesce(func.sum(SessionTelemetry.text_image_tokens), 0),
            func.coalesce(func.sum(SessionTelemetry.output_tokens), 0),
            func.coalesce(func.sum(SessionTelemetry.estimated_cost_usd), 0),
        )
    ).one()
    sessions, audio, text_img, out, cost = row
    visits = session.scalar(select(func.count(WorkOrder.id))) or 0
    cost = Decimal(cost)
    minutes_saved = visits * MINUTES_SAVED_PER_VISIT
    return {
        "sessions": sessions,
        "visits_submitted": visits,
        "tokens": {
            "audio_input": audio,
            "text_image_input": text_img,
            "output": out,
            "total": audio + text_img + out,
        },
        "total_cost_usd": float(cost),
        "avg_cost_per_session_usd": float(cost / sessions) if sessions else 0.0,
        "estimated_minutes_saved": minutes_saved,
        "estimated_labor_value_saved_usd": round(minutes_saved / 60 * LABOR_RATE_USD_PER_HOUR, 2),
        "assumptions": {
            "model": settings.gemini_model,
            "price_per_1m_tokens_usd": {
                "audio_input": settings.price_audio_in_per_m,
                "text_image_input": settings.price_text_in_per_m,
                "output": settings.price_output_per_m,
            },
            "minutes_saved_per_visit": MINUTES_SAVED_PER_VISIT,
            "labor_rate_usd_per_hour": LABOR_RATE_USD_PER_HOUR,
            "note": "Prices are configurable estimates; verify against current Vertex AI pricing.",
        },
    }
