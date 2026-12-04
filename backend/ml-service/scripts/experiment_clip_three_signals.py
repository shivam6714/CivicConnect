"""Isolated CLIP experiment evaluating three signals together:
1. Uploaded complaint image
2. Citizen's text description
3. Citizen-selected website category

Usage:
    python scripts/experiment_clip_three_signals.py \
        --image path/to/image.jpg \
        --text "Water-filled pothole on the main road" \
        --category POTHOLE_ROAD
"""

import argparse
import sys
import time
from pathlib import Path

MODEL_ID = "openai/clip-vit-base-patch32"

# Exact CivicConnect backend/frontend GrievanceCategory enum values and candidate prompts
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

_MODEL_CACHE: dict[str, object] = {}


def load_model_once():
    """Load CLIPModel and CLIPProcessor once (CUDA if available, else CPU)."""
    if _MODEL_CACHE:
        return _MODEL_CACHE["processor"], _MODEL_CACHE["model"], _MODEL_CACHE["device"]

    import torch
    from transformers import CLIPModel, CLIPProcessor

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[Info] Loading {MODEL_ID} on device: {device}")

    try:
        processor = CLIPProcessor.from_pretrained(MODEL_ID)
        model = CLIPModel.from_pretrained(MODEL_ID).to(device)
        model.eval()
    except Exception as exc:
        raise RuntimeError(f"Failed to load model '{MODEL_ID}': {exc}") from exc

    _MODEL_CACHE["processor"] = processor
    _MODEL_CACHE["model"] = model
    _MODEL_CACHE["device"] = device
    return processor, model, device


def extract_pooled_tensor(model_output):
    """Extract pooled tensor for transformers 5.x (BaseModelOutputWithPooling) or raw Tensor."""
    return (
        model_output.pooler_output
        if hasattr(model_output, "pooler_output")
        else model_output
    )


def run_experiment(image_path: Path, text: str, selected_category: str) -> None:
    if not image_path.exists() or not image_path.is_file():
        raise FileNotFoundError(f"Invalid image path: {image_path}")

    cleaned_text = text.strip()
    if not cleaned_text:
        raise ValueError("Complaint description (--text) cannot be empty.")

    if selected_category not in CATEGORY_PROMPTS:
        raise ValueError(
            f"Invalid category '{selected_category}'. Must be one of: {', '.join(VALID_CATEGORIES)}"
        )

    import torch
    import torch.nn.functional as F
    from PIL import Image, UnidentifiedImageError

    try:
        image = Image.open(image_path).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"Could not open image '{image_path}': {exc}") from exc

    processor, model, device = load_model_once()

    # Flatten candidate prompts while keeping their parent category key
    prompt_entries: list[tuple[str, str]] = [
        (cat, prompt)
        for cat, prompts in CATEGORY_PROMPTS.items()
        for prompt in prompts
    ]
    all_texts = [cleaned_text] + [prompt for _, prompt in prompt_entries]

    start_time = time.perf_counter()

    # Encode image once and all texts (citizen description + category prompts) in one batch
    inputs = processor(
        text=all_texts,
        images=image,
        return_tensors="pt",
        padding=True,
    ).to(device)

    with torch.inference_mode():
        image_features = extract_pooled_tensor(
            model.get_image_features(pixel_values=inputs["pixel_values"])
        )
        text_features = extract_pooled_tensor(
            model.get_text_features(
                input_ids=inputs["input_ids"],
                attention_mask=inputs["attention_mask"],
            )
        )

        # L2-normalize embeddings for cosine similarity
        image_embedding = F.normalize(image_features, p=2, dim=-1)
        text_embeddings = F.normalize(text_features, p=2, dim=-1)

        # Index 0 is the citizen's description; indices 1..N are category candidate prompts
        desc_embedding = text_embeddings[0:1]
        prompt_embeddings = text_embeddings[1:]

        desc_image_sim = (image_embedding @ desc_embedding.T).item()
        prompt_sims = (image_embedding @ prompt_embeddings.T).squeeze(0).tolist()

    inference_ms = (time.perf_counter() - start_time) * 1000

    # Find best matching prompt and highest cosine similarity score per category
    best_per_category: list[tuple[str, str, float]] = []
    for cat in VALID_CATEGORIES:
        cat_matches = [
            (prompt, score)
            for (entry_cat, prompt), score in zip(prompt_entries, prompt_sims)
            if entry_cat == cat
        ]
        best_prompt, best_score = max(cat_matches, key=lambda item: item[1])
        best_per_category.append((cat, best_prompt, best_score))

    ranked_categories = sorted(best_per_category, key=lambda item: item[2], reverse=True)
    top_category, _, top_score = ranked_categories[0]

    # Transparent admin-review comparison (no universal thresholds, no auto-rejection)
    category_matches_top = selected_category == top_category
    selected_score = next(
        score for cat, _, score in best_per_category if cat == selected_category
    )

    print(f"\nDevice: {device}")
    print(f"Inference time: {inference_ms:.2f} ms")
    print(f"Image embedding shape: {tuple(image_embedding.shape)}")
    print(f"Description embedding shape: {tuple(desc_embedding.shape)}")
    print(f"Category prompt embeddings shape: {tuple(prompt_embeddings.shape)}")

    print("\nCategory Cosine Similarity Ranking (NOT calibrated probabilities):")
    for idx, (cat, best_prompt, score) in enumerate(ranked_categories, start=1):
        marker = " <-- [SELECTED]" if cat == selected_category else ""
        print(f"  {idx}. {cat:<22s} similarity={score:.4f} | best_prompt={best_prompt!r}{marker}")

    print("\nThree-Signal Summary (Admin-Review Evidence Only):")
    print(f"  Citizen-selected category       : {selected_category} (image similarity={selected_score:.4f})")
    print(f"  Highest-scoring image category  : {top_category} (image similarity={top_score:.4f})")
    print(f"  Description / image similarity  : {desc_image_sim:.4f}")
    print(f"  Selected == Top image category  : {category_matches_top}")
    if category_matches_top:
        print("  Consistency note                : Selected category aligns with top image-category match.")
    else:
        print(
            f"  Consistency note                : Selected category ({selected_category}) differs from "
            f"top image match ({top_category}); flag for admin review."
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Three-signal CLIP experiment (image + description + category) for CivicConnect."
    )
    parser.add_argument("--image", required=True, type=Path, help="Path to input image.")
    parser.add_argument("--text", required=True, type=str, help="Citizen complaint description.")
    parser.add_argument(
        "--category",
        required=True,
        type=str,
        choices=VALID_CATEGORIES,
        help="Citizen-selected GrievanceCategory enum value.",
    )
    args = parser.parse_args()

    try:
        run_experiment(args.image, args.text, args.category)
        return 0
    except Exception as exc:
        print(f"[Error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
