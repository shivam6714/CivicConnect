from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.schemas.analysis import ComplaintAnalysisResponse
from app.services.clip_service import VALID_CATEGORIES, get_clip_analyzer

router = APIRouter(prefix="/api/v1", tags=["analysis"])

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB safety cap


@router.post("/analyze-complaint", response_model=ComplaintAnalysisResponse)
async def analyze_complaint(
    image: UploadFile = File(...),
    description: str = Form(...),
    selected_category: str = Form(...),
) -> ComplaintAnalysisResponse:
    """Analyze a citizen complaint image, description, and selected category using CLIP."""
    if selected_category not in VALID_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid selected_category '{selected_category}'. Must be one of: {', '.join(VALID_CATEGORIES)}",
        )

    if not description.strip():
        raise HTTPException(status_code=400, detail="Description cannot be empty.")

    image_bytes = await image.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="Uploaded image exceeds 10 MB limit.")

    try:
        analyzer = get_clip_analyzer()
        return analyzer.analyze(
            image_bytes=image_bytes,
            description=description,
            selected_category=selected_category,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
