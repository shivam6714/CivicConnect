import io
import logging
import time
from typing import Any

import torch
import torch.nn.functional as F
from PIL import Image, UnidentifiedImageError
from transformers import CLIPModel, CLIPProcessor

from app.schemas.analysis import CategoryScore, ComplaintAnalysisResponse

logger = logging.getLogger(__name__)

MODEL_ID = "openai/clip-vit-base-patch32"
MODEL_VERSION = "clip-vit-base-patch32-v1"
AMBIGUITY_MARGIN_THRESHOLD = 0.02

CATEGORY_PROMPTS: dict[str, list[str]] = {
    "POTHOLE_ROAD": [
        "a photograph of a pothole in an asphalt road",
        "a photograph of a cracked and damaged road surface",
    ],
    "STREET_LIGHT": [
        "a photograph of a broken or damaged streetlight pole",
        "a photograph of a non-working street lamp at night or dusk",
    ],
    "GARBAGE_ACCUMULATION": [
        "a photograph of a pile of garbage dumped on the roadside",
        "a photograph of an overflowing public dustbin with litter",
    ],
    "DRAINAGE_SEWAGE": [
        "a photograph of a blocked or overflowing roadside drain",
        "a photograph of an open uncovered manhole or sewage overflow",
    ],
    "WATER_SUPPLY": [
        "a photograph of water leaking from a broken pipe on the street",
        "a photograph of a waterlogged or flooded street from a pipe leak",
    ],
    "ENCROACHMENT": [
        "a photograph of an illegal encroachment blocking a public footpath or road",
        "a photograph of unauthorized structures or stalls occupying public space",
    ],
    "OTHER": [
        "a photograph of a fallen tree or damaged public infrastructure hazard",
        "a photograph of a general civic hazard on a public street",
    ],
}

VALID_CATEGORIES = tuple(CATEGORY_PROMPTS.keys())


def _extract_pooled_tensor(model_output: Any) -> torch.Tensor:
    return (
        model_output.pooler_output
        if hasattr(model_output, "pooler_output")
        else model_output
    )


class ClipComplaintAnalyzer:
    """Singleton CLIP analyzer that loads the model once and pre-encodes category prompts."""

    def __init__(self) -> None:
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        logger.info("Loading %s on device=%s", MODEL_ID, self.device)
        self.processor = CLIPProcessor.from_pretrained(MODEL_ID)
        self.model = CLIPModel.from_pretrained(MODEL_ID).to(self.device)
        self.model.eval()

        # Pre-encode and normalize all category prompts once
        self._prompt_entries: list[tuple[str, str]] = [
            (cat, prompt)
            for cat, prompts in CATEGORY_PROMPTS.items()
            for prompt in prompts
        ]
        prompt_texts = [prompt for _, prompt in self._prompt_entries]
        text_inputs = self.processor(
            text=prompt_texts, return_tensors="pt", padding=True
        ).to(self.device)

        with torch.inference_mode():
            text_features = _extract_pooled_tensor(
                self.model.get_text_features(
                    input_ids=text_inputs["input_ids"],
                    attention_mask=text_inputs["attention_mask"],
                )
            )
            self._prompt_embeddings = F.normalize(text_features, p=2, dim=-1)

    def analyze(
        self, image_bytes: bytes, description: str, selected_category: str
    ) -> ComplaintAnalysisResponse:
        if selected_category not in CATEGORY_PROMPTS:
            raise ValueError(
                f"Invalid category '{selected_category}'. Must be one of: {', '.join(VALID_CATEGORIES)}"
            )

        cleaned_desc = description.strip()
        if not cleaned_desc:
            raise ValueError("Description cannot be empty.")

        try:
            image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError(f"Invalid or unsupported image file: {exc}") from exc

        start_time = time.perf_counter()

        inputs = self.processor(
            text=[cleaned_desc],
            images=image,
            return_tensors="pt",
            padding=True,
        ).to(self.device)

        with torch.inference_mode():
            image_features = _extract_pooled_tensor(
                self.model.get_image_features(pixel_values=inputs["pixel_values"])
            )
            desc_features = _extract_pooled_tensor(
                self.model.get_text_features(
                    input_ids=inputs["input_ids"],
                    attention_mask=inputs["attention_mask"],
                )
            )

            image_embedding = F.normalize(image_features, p=2, dim=-1)
            desc_embedding = F.normalize(desc_features, p=2, dim=-1)

            # Signal 1: Image vs all category prompts
            img_prompt_sims = (image_embedding @ self._prompt_embeddings.T).squeeze(0).tolist()
            # Signal 2: Image vs citizen description
            desc_image_sim = float((image_embedding @ desc_embedding.T).item())
            # Signal 3: Citizen description vs selected category prompts (CLIP text space)
            desc_prompt_sims = (desc_embedding @ self._prompt_embeddings.T).squeeze(0).tolist()

        inference_ms = (time.perf_counter() - start_time) * 1000

        # Best prompt & score per category for Signal 1
        best_per_category: list[CategoryScore] = []
        category_scores: dict[str, float] = {}
        for cat in VALID_CATEGORIES:
            cat_matches = [
                (prompt, float(score))
                for (entry_cat, prompt), score in zip(self._prompt_entries, img_prompt_sims)
                if entry_cat == cat
            ]
            best_prompt, best_score = max(cat_matches, key=lambda item: item[1])
            category_scores[cat] = round(best_score, 6)
            best_per_category.append(
                CategoryScore(
                    category=cat,
                    similarity=round(best_score, 6),
                    best_prompt=best_prompt,
                )
            )

        ranked = sorted(best_per_category, key=lambda item: item.similarity, reverse=True)
        suggested_category = ranked[0].category
        top_score = ranked[0].similarity
        second_score = ranked[1].similarity if len(ranked) > 1 else top_score
        category_margin = round(top_score - second_score, 6)

        # Signal 3: max similarity between description and selected category's prompts
        selected_desc_matches = [
            float(score)
            for (entry_cat, _), score in zip(self._prompt_entries, desc_prompt_sims)
            if entry_cat == selected_category
        ]
        desc_category_sim = round(max(selected_desc_matches), 6)

        is_category_match = selected_category == suggested_category
        is_ambiguous = category_margin < AMBIGUITY_MARGIN_THRESHOLD
        review_required = (not is_category_match) or is_ambiguous

        return ComplaintAnalysisResponse(
            status="completed",
            model=MODEL_ID,
            model_version=MODEL_VERSION,
            suggested_category=suggested_category,
            selected_category=selected_category,
            selected_category_similarity=category_scores[selected_category],
            category_scores=category_scores,
            ranked_categories=ranked,
            description_image_similarity=round(desc_image_sim, 6),
            description_category_similarity=desc_category_sim,
            category_margin=category_margin,
            is_category_match=is_category_match,
            is_ambiguous=is_ambiguous,
            review_required=review_required,
            inference_time_ms=round(inference_ms, 2),
        )


_analyzer: ClipComplaintAnalyzer | None = None


def get_clip_analyzer() -> ClipComplaintAnalyzer:
    global _analyzer
    if _analyzer is None:
        _analyzer = ClipComplaintAnalyzer()
    return _analyzer
