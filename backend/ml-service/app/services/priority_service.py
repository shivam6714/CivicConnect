import io
import logging
import re
import time

import torch
import torch.nn.functional as F
from PIL import Image, UnidentifiedImageError

from app.schemas.priority import (
    PriorityAssessmentResponse,
    PriorityLevel,
    ReliabilityLevel,
    SafetyRiskLevel,
)
from app.services.clip_service import _extract_pooled_tensor, get_clip_analyzer

logger = logging.getLogger(__name__)

PRIORITY_MODEL_VERSION = "hybrid-clip-rules-v2"

# Minimum CLIP cosine-similarity margin required before a visual cue can escalate priority
VISUAL_ESCALATION_MARGIN = 0.03

VISUAL_HAZARD_CUES: list[tuple[str, str, PriorityLevel]] = [
    ("exposed electrical wires", "a photograph of exposed hanging electrical wires or sparking pole", "CRITICAL"),
    ("open uncovered manhole", "a photograph of an open uncovered manhole on a street", "CRITICAL"),
    ("major road collapse", "a photograph of a collapsed road or deep sinkhole", "CRITICAL"),
    ("severe street flooding", "a photograph of severe deep flooding submerging a street", "HIGH"),
    ("large dangerous pothole", "a photograph of a large deep pothole on a busy road", "HIGH"),
    ("major garbage accumulation", "a photograph of a large heap of garbage blocking a street", "HIGH"),
    ("moderate pothole or road crack", "a photograph of a small or moderate pothole or cracked asphalt", "MEDIUM"),
    ("localized drainage or waterlogging", "a photograph of a blocked drain or shallow waterlogging", "MEDIUM"),
    ("broken streetlight", "a photograph of a damaged or non-working streetlight", "MEDIUM"),
    ("minor pavement or litter issue", "a photograph of minor pavement wear or small localized litter", "LOW"),
]

# Negation patterns that neutralize hazard terms when explicitly negated
NEGATION_PATTERNS = (
    r"\bnot\s+blocking\s+(?:the\s+)?traffic\b",
    r"\bnot\s+blocking\s+(?:the\s+)?road\b",
    r"\bno\s+traffic\s+blockage\b",
    r"\bnot\s+severe\b",
    r"\bno\s+immediate\s+danger\b",
    r"\bno\s+danger\b",
    r"\bnot\s+dangerous\b",
    r"\bnot\s+exposed\b",
    r"\bnot\s+flooded\b",
    r"\bno\s+flooding\b",
)

GLOBAL_CRITICAL_TERMS = (
    "exposed wire",
    "exposed live wire",
    "live wire",
    "electrocution",
    "sparking",
    "road collapse",
    "bridge collapse",
    "sinkhole",
    "danger to life",
    "life-threatening",
    "fatal",
    "threatening people",
    "severe flooding",
)

MINOR_TERMS = (
    "minor",
    "small",
    "slight",
    "tiny",
    "localized",
    "cosmetic",
    "surface crack",
    "single",
    "household",
    "little",
    "light litter",
)

SERIOUS_CONTEXT_TERMS = (
    "blocking traffic",
    "blocking road",
    "blocking the road",
    "blocking emergency",
    "emergency access",
    "busy road",
    "main road",
    "highway",
    "major",
    "large",
    "deep",
    "massive",
    "widespread",
    "overflowing",
    "continuous",
    "submerged",
    "multiple",
)

CATEGORY_CRITICAL_TERMS: dict[str, tuple[str, ...]] = {
    "POTHOLE_ROAD": ("road collapse", "sinkhole", "bridge collapse", "caved in"),
    "STREET_LIGHT": ("exposed wire", "live wire", "electrocution", "sparking", "hanging wire"),
    "GARBAGE_ACCUMULATION": ("toxic", "hazardous waste", "medical waste", "biohazard", "chemical"),
    "DRAINAGE_SEWAGE": ("open manhole", "uncovered manhole", "severe flooding", "sewage flooding"),
    "WATER_SUPPLY": ("burst main", "major flooding", "submerged", "structural damage"),
    "ENCROACHMENT": ("blocking emergency", "emergency access", "ambulance", "fire engine"),
    "OTHER": ("immediate danger", "life-threatening", "collapse", "electrocution"),
}

CATEGORY_HIGH_TERMS: dict[str, tuple[str, ...]] = {
    "POTHOLE_ROAD": ("large pothole", "deep pothole", "busy road", "main road", "highway", "accident"),
    "STREET_LIGHT": ("multiple streetlights", "entire street dark", "fallen pole", "damaged pole"),
    "GARBAGE_ACCUMULATION": ("large accumulation", "blocking road", "blocking traffic", "massive heap", "overflowing dump"),
    "DRAINAGE_SEWAGE": ("sewage overflow", "overflowing drain", "stagnant water", "waterlogging", "flooded"),
    "WATER_SUPPLY": ("continuous leakage", "broken pipe", "major leak", "flooding street"),
    "ENCROACHMENT": ("blocking road", "blocking traffic", "blocking footpath", "serious hazard"),
    "OTHER": ("serious hazard", "fallen tree", "obstructed road", "blocking road"),
}


def _strip_negated_phrases(text_lower: str) -> str:
    cleaned = text_lower
    for pattern in NEGATION_PATTERNS:
        cleaned = re.sub(pattern, " ", cleaned)
    return cleaned


def _assess_text_priority(
    description: str, selected_category: str
) -> tuple[PriorityLevel, list[str], bool]:
    """Assess priority from text description using category-specific context and negation handling."""
    desc_lower = description.lower()
    sanitized = _strip_negated_phrases(desc_lower)
    indicators: list[str] = []

    cat_critical = CATEGORY_CRITICAL_TERMS.get(selected_category, ())
    cat_high = CATEGORY_HIGH_TERMS.get(selected_category, ())

    has_minor = any(term in sanitized for term in MINOR_TERMS)
    has_critical = any(term in sanitized for term in GLOBAL_CRITICAL_TERMS) or any(
        term in sanitized for term in cat_critical
    )
    has_high = any(term in sanitized for term in cat_high) or any(
        term in sanitized for term in SERIOUS_CONTEXT_TERMS
    )

    if sanitized != desc_lower:
        indicators.append("Negated hazard phrases detected and excluded from escalation.")

    if has_critical:
        indicators.append(f"Critical safety indicators detected for {selected_category}.")
        return "CRITICAL", indicators, has_minor

    if has_high and not has_minor:
        indicators.append(f"Serious disruption or hazard indicators detected for {selected_category}.")
        return "HIGH", indicators, has_minor

    if has_minor and not has_high:
        indicators.append(f"Minor/localized indicators detected for {selected_category}.")
        return "LOW", indicators, True

    if has_minor and has_high:
        indicators.append(f"Mixed minor and serious indicators for {selected_category}; using moderate priority.")
        return "MEDIUM", indicators, True

    indicators.append(f"Moderate civic issue context for {selected_category}.")
    return "MEDIUM", indicators, False


def assess_complaint_priority(
    description: str,
    selected_category: str,
    image_bytes: bytes | None = None,
) -> PriorityAssessmentResponse:
    """Assess complaint priority using category-specific text context and conservative CLIP visual cues."""
    start_time = time.perf_counter()
    cleaned_desc = description.strip()

    text_level, indicators, has_minor_text = _assess_text_priority(
        cleaned_desc, selected_category
    )

    visual_level: PriorityLevel | None = None
    top_visual_cue: str | None = None
    visual_margin: float = 0.0

    if image_bytes:
        try:
            image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError(f"Invalid or unsupported image file: {exc}") from exc

        analyzer = get_clip_analyzer()
        cue_prompts = [prompt for _, prompt, _ in VISUAL_HAZARD_CUES]
        inputs = analyzer.processor(
            text=cue_prompts,
            images=image,
            return_tensors="pt",
            padding=True,
        ).to(analyzer.device)

        with torch.inference_mode():
            img_feat = _extract_pooled_tensor(
                analyzer.model.get_image_features(pixel_values=inputs["pixel_values"])
            )
            txt_feat = _extract_pooled_tensor(
                analyzer.model.get_text_features(
                    input_ids=inputs["input_ids"],
                    attention_mask=inputs["attention_mask"],
                )
            )
            img_emb = F.normalize(img_feat, p=2, dim=-1)
            txt_emb = F.normalize(txt_feat, p=2, dim=-1)
            sims = (img_emb @ txt_emb.T).squeeze(0).tolist()

        ranked_cues = sorted(
            zip(VISUAL_HAZARD_CUES, sims),
            key=lambda item: item[1],
            reverse=True,
        )
        (cue_label, _, cue_level), top_sim = ranked_cues[0]
        second_sim = ranked_cues[1][1] if len(ranked_cues) > 1 else top_sim
        visual_margin = float(top_sim - second_sim)
        top_visual_cue = cue_label
        visual_level = cue_level
        indicators.append(
            f"Top visual cue: '{cue_label}' (CLIP cosine similarity {top_sim:.3f}, margin {visual_margin:.3f})."
        )
    else:
        indicators.append("No image provided; assessment relies on text description only.")

    # Combine text and visual cues conservatively:
    # - Never let an ambiguous visual cue (margin < VISUAL_ESCALATION_MARGIN) escalate priority.
    # - Never let a visual cue override explicit minor/non-blocking text context.
    rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
    if visual_level is None:
        suggested: PriorityLevel = text_level
    elif text_level == "CRITICAL":
        suggested = "CRITICAL"
    elif has_minor_text:
        suggested = text_level
    elif visual_margin >= VISUAL_ESCALATION_MARGIN and rank[visual_level] > rank[text_level]:
        suggested = visual_level
    else:
        suggested = text_level

    safety_map: dict[PriorityLevel, SafetyRiskLevel] = {
        "LOW": "LOW",
        "MEDIUM": "MODERATE",
        "HIGH": "HIGH",
        "CRITICAL": "SEVERE",
    }
    safety_risk = safety_map[suggested]

    is_uncertain = (image_bytes is None) or (visual_margin < 0.015) or (len(cleaned_desc) < 15)
    reliability: ReliabilityLevel = "LOW" if is_uncertain else "MODERATE"
    review_required = (suggested in ("CRITICAL", "HIGH")) or is_uncertain

    reason_parts = [
        f"Suggested {suggested} priority for category {selected_category}.",
        f"Text context: {text_level}.",
    ]
    if top_visual_cue:
        reason_parts.append(f"Visual cue: {top_visual_cue} ({visual_level}, margin {visual_margin:.3f}).")
    if review_required:
        reason_parts.append("Flagged for administrator verification.")

    inference_ms = (time.perf_counter() - start_time) * 1000

    return PriorityAssessmentResponse(
        status="completed",
        suggested_priority=suggested,
        priority_reason=" ".join(reason_parts),
        severity_indicators=indicators,
        safety_risk=safety_risk,
        reliability=reliability,
        review_required=review_required,
        model="openai/clip-vit-base-patch32+rules",
        model_version=PRIORITY_MODEL_VERSION,
        inference_time_ms=round(inference_ms, 2),
    )
