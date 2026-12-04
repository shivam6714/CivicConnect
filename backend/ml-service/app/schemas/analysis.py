from pydantic import BaseModel, Field


class CategoryScore(BaseModel):
    category: str
    similarity: float
    best_prompt: str


class ComplaintAnalysisResponse(BaseModel):
    status: str = "completed"
    model: str
    model_version: str
    suggested_category: str
    selected_category: str
    selected_category_similarity: float
    category_scores: dict[str, float]
    ranked_categories: list[CategoryScore]
    description_image_similarity: float
    description_category_similarity: float
    category_margin: float = Field(
        description="Difference between highest and second-highest image-category similarity scores."
    )
    is_category_match: bool
    is_ambiguous: bool
    review_required: bool
    inference_time_ms: float
