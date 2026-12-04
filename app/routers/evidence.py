"""Photo upload and visual fault verification."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.auth import AnyUser, Technician
from app.idempotency import require_idempotency_key, run_idempotent
from app.schemas import PhotoUpload, VerifyFaultRequest
from app.services import photos, vision

router = APIRouter(prefix="/api", tags=["evidence"])
IdemKey = Annotated[str, Depends(require_idempotency_key)]
Vision = Annotated[vision.VisionClient, Depends(vision.get_vision_client)]


@router.post("/photos", status_code=201)
def upload_photo(actor: Technician, key: IdemKey, body: PhotoUpload) -> JSONResponse:
    return run_idempotent(
        key=key,
        actor=actor,
        endpoint="POST /api/photos",
        payload=body,
        handler=lambda s: (201, photos.upload(s, actor, body)),
    ).to_response()


@router.post("/vision/verify-fault", status_code=201)
def verify_fault(actor: AnyUser, key: IdemKey, client: Vision, body: VerifyFaultRequest) -> JSONResponse:
    return run_idempotent(
        key=key,
        actor=actor,
        endpoint="POST /api/vision/verify-fault",
        payload=body,
        handler=lambda s: (201, vision.verify_fault(s, actor, client, body)),
    ).to_response()
