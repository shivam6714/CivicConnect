from fastapi import APIRouter

from app.config import settings
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Return service health status and version."""
    return HealthResponse(
        service=settings.service_name,
        status="ok",
        version=settings.api_version,
    )
