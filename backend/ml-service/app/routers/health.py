from fastapi import APIRouter, HTTPException

from app.config import settings
from app.schemas.health import HealthResponse
from app.services.clip_service import _analyzer

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Return service health status and version (503 if model failed to load)."""
    if _analyzer is None:
        raise HTTPException(
            status_code=503,
            detail="ML model is not loaded.",
        )
    return HealthResponse(
        service=settings.service_name,
        status="ok",
        version=settings.api_version,
    )
