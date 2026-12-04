from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.schemas.priority import PriorityAssessmentResponse
from app.services.clip_service import VALID_CATEGORIES
from app.services.priority_service import assess_complaint_priority

router = APIRouter(prefix="/api/v1", tags=["priority"])

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB


@router.post("/assess-priority", response_model=PriorityAssessmentResponse)
async def assess_priority(
    description: str = Form(...),
    selected_category: str = Form(...),
    image: UploadFile | None = File(default=None),
) -> PriorityAssessmentResponse:
    """Assess complaint priority using hybrid text context and CLIP visual cues."""
    if selected_category not in VALID_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid selected_category '{selected_category}'.",
        )

    if not description.strip():
        raise HTTPException(status_code=400, detail="Description cannot be empty.")

    image_bytes: bytes | None = None
    if image is not None:
        image_bytes = await image.read()
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=400, detail="Uploaded image exceeds 10 MB limit.")
        if len(image_bytes) == 0:
            image_bytes = None

    try:
        return assess_complaint_priority(
            description=description,
            selected_category=selected_category,
            image_bytes=image_bytes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
