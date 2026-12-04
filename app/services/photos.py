import base64
import binascii

from sqlalchemy.orm import Session

from app.auth import Actor
from app.errors import ServiceError
from app.ids import new_id
from app.models import Photo, Visit
from app.schemas import PhotoUpload
from app.services import audit

MAX_PHOTO_BYTES = 400 * 1024  # client compresses to <=200 KB; leave headroom


def ensure_visit(session: Session, actor: Actor, visit_id: str) -> Visit:
    """Get or create the visit; visits belong to the technician who started them."""
    visit = session.get(Visit, visit_id)
    if visit is None:
        if actor.role != "technician":
            raise ServiceError(404, "visit_not_found", f"Visit {visit_id} not found")
        visit = Visit(id=visit_id, technician_id=actor.id)
        session.add(visit)
        session.flush()
    elif actor.role == "technician" and visit.technician_id != actor.id:
        raise ServiceError(403, "visit_forbidden", "Visit belongs to another technician")
    return visit


def decode_image(image_base64: str) -> bytes:
    data = image_base64.split(",", 1)[1] if image_base64.startswith("data:") else image_base64
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ServiceError(422, "invalid_image", "image_base64 is not valid base64") from exc
    if not raw:
        raise ServiceError(422, "invalid_image", "Image is empty")
    if len(raw) > MAX_PHOTO_BYTES:
        raise ServiceError(413, "image_too_large", f"Image exceeds {MAX_PHOTO_BYTES // 1024} KB")
    return raw


def upload(session: Session, actor: Actor, req: PhotoUpload) -> dict:
    raw = decode_image(req.image_base64)
    ensure_visit(session, actor, req.visit_id)
    photo = Photo(
        id=new_id("PH"),
        visit_id=req.visit_id,
        data_url=f"data:{req.mime_type};base64,{base64.b64encode(raw).decode()}",
        mime_type=req.mime_type,
    )
    session.add(photo)
    audit_ref = audit.record(
        session,
        actor,
        action="PHOTO_UPLOADED",
        entity_type="photo",
        entity_id=photo.id,
        status="STORED",
        payload={"visit_id": req.visit_id, "bytes": len(raw), "mime_type": req.mime_type},
    )
    return {"photo_id": photo.id, "visit_id": req.visit_id, "bytes": len(raw), "audit_ref": audit_ref}


def load_photo(session: Session, visit_id: str, photo_id: str) -> tuple[Photo, bytes]:
    photo = session.get(Photo, photo_id)
    if photo is None or photo.visit_id != visit_id:
        raise ServiceError(404, "photo_not_found", f"Photo {photo_id} not found for visit {visit_id}")
    return photo, decode_image(photo.data_url)
