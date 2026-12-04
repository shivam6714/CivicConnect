from typing import Literal
from pydantic import BaseModel, Field

PriorityLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
SafetyRiskLevel = Literal["LOW", "MODERATE", "HIGH", "SEVERE"]
ReliabilityLevel = Literal["LOW", "MODERATE"]


class PriorityAssessmentResponse(BaseModel):
    status: str = "completed"
    suggested_priority: PriorityLevel
    priority_reason: str
    severity_indicators: list[str] = Field(default_factory=list)
    safety_risk: SafetyRiskLevel
    reliability: ReliabilityLevel = Field(
        description="Qualitative assessment reliability indicator (not a calibrated probability)."
    )
    review_required: bool
    model: str
    model_version: str
    inference_time_ms: float
