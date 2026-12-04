"""Isolated experiment script for OpenAI CLIP zero-shot civic issue classification and embeddings.

Usage:
    python scripts/experiment_clip.py --image path/to/image.jpg
"""

import argparse
import sys
import time
from pathlib import Path

MODEL_ID = "openai/clip-vit-base-patch32"

CATEGORY_PROMPTS: list[tuple[str, str]] = [
    ("Pothole", "a photograph of a pothole in an asphalt road"),
    ("Cracked road", "a photograph of a cracked and damaged road surface"),
    ("Garbage pile", "a photograph of a pile of garbage dumped on the roadside"),
    ("Overflowing dustbin", "a photograph of an overflowing public dustbin with litter"),
    ("Blocked drainage", "a photograph of a blocked or overflowing roadside drain"),
    ("Waterlogging", "a photograph of a waterlogged or flooded street"),
    ("Water leakage", "a photograph of water leaking from a broken pipe on the street"),
    ("Broken streetlight", "a photograph of a broken or damaged streetlight pole"),
    ("Open manhole", "a photograph of an open uncovered manhole on a road"),
    ("Damaged footpath", "a photograph of a broken and damaged pedestrian footpath"),
    ("Fallen tree", "a photograph of a fallen tree blocking a road or street"),
    ("Normal road", "a photograph of a clean, intact, normal road with no damage"),
]

_MODEL_CACHE: dict[str, object] = {}


def load_model_once():
    """Load CLIPModel and CLIPProcessor once on CPU and reuse across calls."""
    if _MODEL_CACHE:
        return _MODEL_CACHE["processor"], _MODEL_CACHE["model"], _MODEL_CACHE["device"]

    from transformers import CLIPModel, CLIPProcessor

    device = "cpu"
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


def run_experiment(image_path: Path) -> None:
    if not image_path.exists() or not image_path.is_file():
        raise FileNotFoundError(f"Invalid image path: {image_path}")

    import torch
    import torch.nn.functional as F
    from PIL import Image, UnidentifiedImageError

    try:
        image = Image.open(image_path).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"Could not open image '{image_path}': {exc}") from exc

    processor, model, device = load_model_once()
    categories = [cat for cat, _ in CATEGORY_PROMPTS]
    prompts = [prompt for _, prompt in CATEGORY_PROMPTS]

    start_time = time.perf_counter()
    inputs = processor(
        text=prompts,
        images=image,
        return_tensors="pt",
        padding=True,
    ).to(device)

    with torch.inference_mode():
        image_outputs = model.get_image_features(pixel_values=inputs["pixel_values"])
        text_outputs = model.get_text_features(
            input_ids=inputs["input_ids"],
            attention_mask=inputs["attention_mask"],
        )

        image_features = (
            image_outputs.pooler_output
            if hasattr(image_outputs, "pooler_output")
            else image_outputs
        )
        text_features = (
            text_outputs.pooler_output
            if hasattr(text_outputs, "pooler_output")
            else text_outputs
        )

        # Normalize embeddings for cosine similarity
        image_embedding = F.normalize(image_features, p=2, dim=-1)
        text_embeddings = F.normalize(text_features, p=2, dim=-1)

        similarity_scores = (image_embedding @ text_embeddings.T).squeeze(0).tolist()

    inference_ms = (time.perf_counter() - start_time) * 1000

    ranked = sorted(
        zip(categories, prompts, similarity_scores),
        key=lambda item: item[2],
        reverse=True,
    )

    print(f"\nDevice: {device}")
    print(f"Inference time: {inference_ms:.2f} ms")
    print(f"Normalized image embedding shape: {tuple(image_embedding.shape)}")
    print(f"Image embedding L2 norm: {image_embedding.norm(p=2, dim=-1).item():.6f}")
    print("\nRanked Categories (CLIP cosine similarity scores, NOT calibrated probabilities):")
    for idx, (category, _, score) in enumerate(ranked, start=1):
        print(f"  {idx:2d}. {category:<20s} similarity={score:.4f}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Local OpenAI CLIP experiment for CivicConnect."
    )
    parser.add_argument("--image", required=True, type=Path, help="Path to input image.")
    args = parser.parse_args()

    try:
        run_experiment(args.image)
        return 0
    except Exception as exc:
        print(f"[Error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
