"""Isolated benchmark script for onnx-community/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M-ONNX.

Measures model size, RAM usage (before load, after load, peak, repeated requests),
initialization time, inference latency, and 3-signal cosine similarity on 6 test images.

Usage:
    python scripts/benchmark_tinyclip_onnx.py
"""

import argparse
import os
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import psutil
from huggingface_hub import hf_hub_download
from PIL import Image
from transformers import AutoTokenizer, CLIPImageProcessor

REPO_ID = "onnx-community/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M-ONNX"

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

TEST_CASES = [
    {
        "name": "pothole (matching)",
        "image": r"C:\Users\msii\Pictures\pothole.jpeg",
        "description": "Large water-filled pothole in the middle of an asphalt road",
        "selected_category": "POTHOLE_ROAD",
    },
    {
        "name": "garbage (matching)",
        "image": r"C:\Users\msii\Pictures\garbage.jpg",
        "description": "Pile of garbage dumped on the roadside",
        "selected_category": "GARBAGE_ACCUMULATION",
    },
    {
        "name": "streetlight (matching)",
        "image": r"C:\Users\msii\Pictures\streetlight.jpg",
        "description": "Damaged streetlight pole on the street",
        "selected_category": "STREET_LIGHT",
    },
    {
        "name": "normalroad (mismatched to POTHOLE_ROAD)",
        "image": r"C:\Users\msii\Pictures\normalroad.jpg",
        "description": "Clean normal asphalt road with no damage",
        "selected_category": "POTHOLE_ROAD",
    },
    {
        "name": "waterlogging (matching WATER_SUPPLY)",
        "image": r"C:\Users\msii\Pictures\waterlogging.jpeg",
        "description": "Waterlogged flooded street after heavy water accumulation",
        "selected_category": "WATER_SUPPLY",
    },
    {
        "name": "manhole (matching DRAINAGE_SEWAGE)",
        "image": r"C:\Users\msii\Pictures\manhole.jpeg",
        "description": "Open uncovered manhole on the road",
        "selected_category": "DRAINAGE_SEWAGE",
    },
    {
        "name": "pothole (deliberate mismatch to GARBAGE_ACCUMULATION)",
        "image": r"C:\Users\msii\Pictures\pothole.jpeg",
        "description": "Overflowing garbage bin blocking the footpath",
        "selected_category": "GARBAGE_ACCUMULATION",
    },
]


def get_rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)


def l2_normalize(arr: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(arr, axis=-1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return arr / norms


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark TinyCLIP ONNX on 6 civic images.")
    parser.add_argument("--model-file", default="onnx/model.onnx", help="ONNX file in repo.")
    args = parser.parse_args()

    ram_before = get_rss_mb()
    print(f"RAM before loading: {ram_before:.2f} MB")

    t0 = time.perf_counter()
    onnx_path = hf_hub_download(repo_id=REPO_ID, filename=args.model_file)
    model_size_mb = Path(onnx_path).stat().st_size / (1024 * 1024)

    image_processor = CLIPImageProcessor.from_pretrained(REPO_ID)
    tokenizer = AutoTokenizer.from_pretrained(REPO_ID)
    sess_options = ort.SessionOptions()
    session = ort.InferenceSession(onnx_path, sess_options, providers=["CPUExecutionProvider"])
    init_ms = (time.perf_counter() - t0) * 1000

    ram_after_load = get_rss_mb()
    print(f"Model file: {args.model_file} ({model_size_mb:.2f} MB)")
    print(f"Init time (download/cache + load): {init_ms:.2f} ms")
    print(f"RAM after loading: {ram_after_load:.2f} MB (delta: +{ram_after_load - ram_before:.2f} MB)")

    print("\nONNX Inputs:")
    for inp in session.get_inputs():
        print(f"  - {inp.name}: {inp.shape} ({inp.type})")
    print("ONNX Outputs:")
    for out in session.get_outputs():
        print(f"  - {out.name}: {out.shape} ({out.type})")

    prompt_entries = [
        (cat, prompt) for cat, prompts in CATEGORY_PROMPTS.items() for prompt in prompts
    ]
    prompt_texts = [p for _, p in prompt_entries]

    peak_ram = ram_after_load
    print("\n--- Running 6-Image + Mismatch Experiments ---")

    for case in TEST_CASES:
        img_path = Path(case["image"])
        if not img_path.exists():
            print(f"\n[SKIP] Missing image: {img_path}")
            continue

        image = Image.open(img_path).convert("RGB")
        all_texts = [case["description"]] + prompt_texts

        t_start = time.perf_counter()
        text_inputs = tokenizer(
            all_texts,
            return_tensors="np",
            padding=True,
            truncation=True,
        )
        image_inputs = image_processor(images=image, return_tensors="np")
        ort_inputs = {
            "input_ids": text_inputs["input_ids"].astype(np.int64),
            "attention_mask": text_inputs["attention_mask"].astype(np.int64),
            "pixel_values": image_inputs["pixel_values"].astype(np.float32),
        }
        outputs = session.run(None, ort_inputs)
        output_map = {out.name: val for out, val in zip(session.get_outputs(), outputs)}

        text_embeds = l2_normalize(output_map["text_embeds"])
        image_embeds = l2_normalize(output_map["image_embeds"])

        desc_emb = text_embeds[0:1]
        prompt_embs = text_embeds[1:]

        desc_img_sim = float((image_embeds @ desc_emb.T).item())
        img_prompt_sims = (image_embeds @ prompt_embs.T).squeeze(0).tolist()
        desc_prompt_sims = (desc_emb @ prompt_embs.T).squeeze(0).tolist()
        infer_ms = (time.perf_counter() - t_start) * 1000

        peak_ram = max(peak_ram, get_rss_mb())

        cat_scores: dict[str, float] = {}
        for cat in CATEGORY_PROMPTS:
            scores = [
                s for (c, _), s in zip(prompt_entries, img_prompt_sims) if c == cat
            ]
            cat_scores[cat] = max(scores)

        ranked = sorted(cat_scores.items(), key=lambda x: x[1], reverse=True)
        top_cat, top_score = ranked[0]
        second_score = ranked[1][1]
        margin = top_score - second_score

        sel_cat = case["selected_category"]
        desc_cat_sim = max(
            s for (c, _), s in zip(prompt_entries, desc_prompt_sims) if c == sel_cat
        )

        print(f"\nCase: {case['name']}")
        print(f"  Inference time: {infer_ms:.2f} ms | Embed dim: {image_embeds.shape[-1]}")
        print(f"  Selected: {sel_cat} | Top Predicted: {top_cat} ({top_score:.4f}) | Margin: {margin:.4f}")
        print(f"  Match: {sel_cat == top_cat} | Desc-Image Sim: {desc_img_sim:.4f} | Desc-Cat Sim: {desc_cat_sim:.4f}")

    # Repeated request RAM stability check
    for _ in range(3):
        peak_ram = max(peak_ram, get_rss_mb())

    ram_end = get_rss_mb()
    print(f"\nPeak RAM during inference: {peak_ram:.2f} MB")
    print(f"Final RAM after repeated checks: {ram_end:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
