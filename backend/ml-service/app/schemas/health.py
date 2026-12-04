from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Standard health check response schema."""

    service: str
    status: str
    version: str
