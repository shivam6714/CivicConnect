"""Experimental script for local Grounding DINO civic issue detection.

Usage:
    python scripts/experiment_grounding_dino.py --image path/to/image.jpg
    python scripts/experiment_grounding_dino.py --image path/to/image.jpg --separate-prompts
"""

import argparse
import sys
import time
from pathlib import Path

DEFAULT_PROMPTS = [
    "pothole",
    "garbage pile",
    "blocked drainage",
    "waterlogged road",
    "broken streetlight",
    "open manhole",
    "water leakage",
    "damaged footpath",
    "fallen tree",
]

DESCRIPTIVE_PROMPTS = [
    "a pothole in a damaged road surface",
    "a pile of garbage dumped on the roadside",
    "a blocked roadside drain",
    "a waterlogged flooded road",
    "a broken streetlight pole or lamp",
    "an open uncovered manhole",
    "a leaking water pipe or water leakage",
    "a damaged broken footpath",
    "a fallen tree blocking the road",
]

DESCRIPTIVE_V2_PROMPTS = [
    "a water-filled pothole in a cracked asphalt road",
    "a pile of garbage dumped on the roadside",
    "a blocked roadside drain",
    "a waterlogged flooded road",
    "a broken streetlight pole or lamp",
    "an open uncovered manhole",
    "a leaking water pipe or water leakage",
    "a damaged broken footpath",
    "a fallen tree blocking the road",
]

MODEL_ID = "IDEA-Research/grounding-dino-base"

_MODEL_CACHE: dict[str, object] = {}


def load_model_once():
    """Load processor and model once and reuse across calls."""
    if _MODEL_CACHE:
        return (
            _MODEL_CACHE["processor"],
            _MODEL_CACHE["model"],
            _MODEL_CACHE["device"],
        )

    import torch
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[Info] Loading {MODEL_ID} on device: {device}")

    try:
        processor = AutoProcessor.from_pretrained(MODEL_ID)
        model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(device)
        model.eval()
    except Exception as exc:
        raise RuntimeError(f"Failed to load model '{MODEL_ID}': {exc}") from exc

    _MODEL_CACHE["processor"] = processor
    _MODEL_CACHE["model"] = model
    _MODEL_CACHE["device"] = device
    return processor, model, device


def format_prompts(prompts: list[str]) -> str:
    """Format text prompts per Grounding DINO model card (lowercase, period-separated)."""
    cleaned = [p.strip().lower().rstrip(".") for p in prompts if p.strip()]
    return ". ".join(cleaned) + "."


def compute_iou(box_a: list[float], box_b: list[float]) -> float:
    """Compute Intersection over Union (IoU) between two [x1, y1, x2, y2] boxes."""
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])

    inter_w = max(0.0, x2 - x1)
    inter_h = max(0.0, y2 - y1)
    inter_area = inter_w * inter_h
    if inter_area == 0.0:
        return 0.0

    area_a = max(0.0, box_a[2] - box_a[0]) * max(0.0, box_a[3] - box_a[1])
    area_b = max(0.0, box_b[2] - box_b[0]) * max(0.0, box_b[3] - box_b[1])
    union_area = area_a + area_b - inter_area
    return inter_area / union_area if union_area > 0.0 else 0.0


def per_class_nms(
    detections: list[tuple[list[float], float, str]],
    iou_threshold: float,
) -> list[tuple[list[float], float, str]]:
    """Filter duplicate/highly overlapping boxes per class label without hiding nearby different issues."""
    kept: list[tuple[list[float], float, str]] = []
    by_label: dict[str, list[tuple[list[float], float, str]]] = {}
    for det in detections:
        by_label.setdefault(det[2], []).append(det)

    for label_dets in by_label.values():
        sorted_dets = sorted(label_dets, key=lambda d: d[1], reverse=True)
        while sorted_dets:
            best = sorted_dets.pop(0)
            kept.append(best)
            sorted_dets = [
                d for d in sorted_dets if compute_iou(best[0], d[0]) < iou_threshold
            ]

    return sorted(kept, key=lambda d: d[1], reverse=True)


def draw_detections(
    image,
    detections: list[tuple[list[float], float, str]],
    output_path: Path,
) -> None:
    """Draw bounding boxes and labels onto the image and save it."""
    from PIL import ImageDraw

    annotated = image.copy()
    draw = ImageDraw.Draw(annotated)

    for box, score, label in detections:
        x1, y1, x2, y2 = [round(v, 2) for v in box]
        draw.rectangle([x1, y1, x2, y2], outline="red", width=3)
        text = f"{label}: {score:.2f}"
        draw.text((x1 + 4, max(0, y1 - 14)), text, fill="red")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    annotated.save(output_path)


def infer_prompts(
    image,
    prompts: list[str],
    processor,
    model,
    device: str,
    box_threshold: float,
    text_threshold: float,
) -> list[tuple[list[float], float, str]]:
    """Run Grounding DINO inference for a list of prompts and return (box, score, label) tuples."""
    import torch

    text_prompt = format_prompts(prompts)
    inputs = processor(images=image, text=text_prompt, return_tensors="pt").to(device)
    with torch.no_grad():
        outputs = model(**inputs)

    results = processor.post_process_grounded_object_detection(
        outputs,
        inputs.input_ids,
        threshold=box_threshold,
        text_threshold=text_threshold,
        target_sizes=[image.size[::-1]],
        text_labels=[prompts],
    )[0]

    boxes = results["boxes"].tolist()
    scores = results["scores"].tolist()
    labels = results.get("text_labels") or results["labels"]
    return list(zip(boxes, scores, labels))


def run_experiment(
    image_path: Path,
    output_path: Path,
    box_threshold: float,
    text_threshold: float,
    iou_threshold: float,
    separate_prompts: bool,
    descriptive: bool,
    descriptive_v2: bool,
) -> None:
    if not image_path.exists() or not image_path.is_file():
        raise FileNotFoundError(f"Invalid image path: {image_path}")

    from PIL import Image, UnidentifiedImageError

    try:
        image = Image.open(image_path).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"Could not open image '{image_path}': {exc}") from exc

    processor, model, device = load_model_once()
    if descriptive_v2:
        prompts = DESCRIPTIVE_V2_PROMPTS
    elif descriptive:
        prompts = DESCRIPTIVE_PROMPTS
    else:
        prompts = DEFAULT_PROMPTS

    start_time = time.perf_counter()
    try:
        if separate_prompts:
            raw_detections: list[tuple[list[float], float, str]] = []
            for prompt in prompts:
                raw_detections.extend(
                    infer_prompts(
                        image, [prompt], processor, model, device, box_threshold, text_threshold
                    )
                )
        else:
            raw_detections = infer_prompts(
                image, prompts, processor, model, device, box_threshold, text_threshold
            )
    except RuntimeError as exc:
        if "out of memory" in str(exc).lower():
            raise MemoryError(f"Memory error during inference on {device}: {exc}") from exc
        raise

    detections = per_class_nms(raw_detections, iou_threshold=iou_threshold)
    inference_ms = (time.perf_counter() - start_time) * 1000

    print(f"\nDevice: {device}")
    print(f"Mode: {'separate-prompts' if separate_prompts else 'combined-prompts'}")
    print(f"Inference time: {inference_ms:.2f} ms")
    print(f"Raw detections: {len(raw_detections)} | After per-class NMS (IoU<{iou_threshold}): {len(detections)}")

    if not detections:
        print("Detections: None above threshold.")
    else:
        print(f"Detections ({len(detections)}):")
        for idx, (box, score, label) in enumerate(detections, start=1):
            rounded_box = [round(v, 2) for v in box]
            print(f"  {idx}. label={label!r}, score={score:.4f}, box={rounded_box}")

    draw_detections(image, detections, output_path)
    print(f"Annotated image saved to: {output_path}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Local Grounding DINO experiment for CivicConnect."
    )
    parser.add_argument("--image", required=True, type=Path, help="Path to input image.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/annotated_output.jpg"),
        help="Path to save annotated output image.",
    )
    parser.add_argument("--box-threshold", type=float, default=0.30)
    parser.add_argument("--text-threshold", type=float, default=0.25)
    parser.add_argument("--iou-threshold", type=float, default=0.50)
    parser.add_argument(
        "--separate-prompts",
        action="store_true",
        help="Run each prompt separately instead of a single combined prompt.",
    )
    parser.add_argument(
        "--descriptive",
        action="store_true",
        help="Use descriptive multi-word civic issue prompts.",
    )
    parser.add_argument(
        "--descriptive-v2",
        action="store_true",
        help="Use alternative descriptive prompts with 'a water-filled pothole in a cracked asphalt road'.",
    )
    args = parser.parse_args()

    try:
        run_experiment(
            args.image,
            args.output,
            args.box_threshold,
            args.text_threshold,
            args.iou_threshold,
            args.separate_prompts,
            args.descriptive,
            args.descriptive_v2,
        )
        return 0
    except Exception as exc:
        print(f"[Error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
