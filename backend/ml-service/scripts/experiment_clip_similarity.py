"""Isolated experiment script for OpenAI CLIP image-text similarity.

Usage:
    python scripts/experiment_clip_similarity.py --image path/to/image.jpg --text "water-filled pothole on road"
"""

import argparse
import sys
import time
from pathlib import Path

MODEL_ID = "openai/clip-vit-base-patch32"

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


def run_experiment(image_path: Path, text: str) -> None:
    if not image_path.exists() or not image_path.is_file():
        raise FileNotFoundError(f"Invalid image path: {image_path}")

    cleaned_text = text.strip()
    if not cleaned_text:
        raise ValueError("Complaint description (--text) cannot be empty.")

    import torch
    import torch.nn.functional as F
    from PIL import Image, UnidentifiedImageError

    try:
        image = Image.open(image_path).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"Could not open image '{image_path}': {exc}") from exc

    processor, model, device = load_model_once()

    start_time = time.perf_counter()
    inputs = processor(
        text=[cleaned_text],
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

        image_embedding = F.normalize(image_features, p=2, dim=-1)
        text_embedding = F.normalize(text_features, p=2, dim=-1)

        cosine_similarity = (image_embedding @ text_embedding.T).item()

    inference_ms = (time.perf_counter() - start_time) * 1000

    print(f"\nDevice: {device}")
    print(f"Inference time: {inference_ms:.2f} ms")
    print(f"Image embedding shape: {tuple(image_embedding.shape)}")
    print(f"Text embedding shape: {tuple(text_embedding.shape)}")
    print(f"Cosine similarity: {cosine_similarity:.4f}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Local OpenAI CLIP image-text similarity experiment for CivicConnect."
    )
    parser.add_argument("--image", required=True, type=Path, help="Path to input image.")
    parser.add_argument("--text", required=True, type=str, help="Citizen complaint description.")
    args = parser.parse_args()

    try:
        run_experiment(args.image, args.text)
        return 0
    except Exception as exc:
        print(f"[Error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
