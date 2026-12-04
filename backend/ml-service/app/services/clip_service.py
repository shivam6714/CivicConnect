import io
import logging
import time

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from PIL import Image, UnidentifiedImageError
from tokenizers import Tokenizer

from app.schemas.analysis import CategoryScore, ComplaintAnalysisResponse

logger = logging.getLogger(__name__)

MODEL_ID = "onnx-community/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M-ONNX"
ONNX_FILENAME = "onnx/model.onnx"
MODEL_VERSION = "tinyclip-vit-8m-text-3m-onnx-v1"
AMBIGUITY_MARGIN_THRESHOLD = 0.02

# Standard CLIP image normalization constants
CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
CLIP_STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
IMAGE_SIZE = 224
MAX_TEXT_LENGTH = 77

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


def _l2_normalize(arr: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(arr, axis=-1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return arr / norms


def _preprocess_image(image: Image.Image) -> np.ndarray:
    """Resize (shortest edge 224, bicubic), center crop 224x224, normalize, NCHW float32."""
    w, h = image.size
    if w < h:
        new_w, new_h = IMAGE_SIZE, int(round(h * IMAGE_SIZE / w))
    else:
        new_w, new_h = int(round(w * IMAGE_SIZE / h)), IMAGE_SIZE
    resized = image.resize((new_w, new_h), Image.Resampling.BICUBIC)
    left = (new_w - IMAGE_SIZE) // 2
    top = (new_h - IMAGE_SIZE) // 2
    cropped = resized.crop((left, top, left + IMAGE_SIZE, top + IMAGE_SIZE))

    arr = np.asarray(cropped, dtype=np.float32) / 255.0
    arr = (arr - CLIP_MEAN) / CLIP_STD
    arr = np.transpose(arr, (2, 0, 1))  # HWC -> CHW
    return np.expand_dims(arr, axis=0)  # 1 x 3 x 224 x 224


class ClipComplaintAnalyzer:
    """Singleton TinyCLIP ONNX analyzer (CPU-only, zero torch/transformers runtime)."""

    def __init__(self) -> None:
        logger.info("Loading %s (%s) on CPUExecutionProvider", MODEL_ID, ONNX_FILENAME)
        onnx_path = hf_hub_download(repo_id=MODEL_ID, filename=ONNX_FILENAME)
        tokenizer_path = hf_hub_download(repo_id=MODEL_ID, filename="tokenizer.json")

        self.tokenizer = Tokenizer.from_file(tokenizer_path)
        self.tokenizer.enable_truncation(max_length=MAX_TEXT_LENGTH)
        self.tokenizer.enable_padding(length=MAX_TEXT_LENGTH)

        sess_options = ort.SessionOptions()
        self.session = ort.InferenceSession(
            onnx_path, sess_options, providers=["CPUExecutionProvider"]
        )
        self._output_names = [out.name for out in self.session.get_outputs()]

        # Pre-encode and L2-normalize all category prompts once at startup
        self._prompt_entries: list[tuple[str, str]] = [
            (cat, prompt)
            for cat, prompts in CATEGORY_PROMPTS.items()
            for prompt in prompts
        ]
        prompt_texts = [prompt for _, prompt in self._prompt_entries]
        dummy_image = np.zeros((1, 3, IMAGE_SIZE, IMAGE_SIZE), dtype=np.float32)
        _, prompt_embeds = self._run_onnx(dummy_image, prompt_texts)
        self._prompt_embeddings = prompt_embeds

    def _tokenize(self, texts: list[str]) -> tuple[np.ndarray, np.ndarray]:
        encodings = self.tokenizer.encode_batch(texts)
        input_ids = np.array([enc.ids for enc in encodings], dtype=np.int64)
        attention_mask = np.array([enc.attention_mask for enc in encodings], dtype=np.int64)
        return input_ids, attention_mask

    def _run_onnx(
        self, pixel_values: np.ndarray, texts: list[str]
    ) -> tuple[np.ndarray, np.ndarray]:
        input_ids, attention_mask = self._tokenize(texts)
        outputs = self.session.run(
            None,
            {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
                "pixel_values": pixel_values,
            },
        )
        out_map = dict(zip(self._output_names, outputs))
        image_embeds = _l2_normalize(out_map["image_embeds"])
        text_embeds = _l2_normalize(out_map["text_embeds"])
        return image_embeds, text_embeds

    def encode_image_and_texts(
        self, image: Image.Image, texts: list[str]
    ) -> tuple[np.ndarray, np.ndarray]:
        """Public helper for downstream services (e.g. priority cues) reusing the same ONNX session."""
        pixel_values = _preprocess_image(image)
        return self._run_onnx(pixel_values, texts)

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

        image_embedding, desc_embedding = self.encode_image_and_texts(
            image, [cleaned_desc]
        )

        # Signal 1: Image vs all category prompts
        img_prompt_sims = (image_embedding @ self._prompt_embeddings.T).squeeze(0).tolist()
        # Signal 2: Image vs citizen description
        desc_image_sim = float((image_embedding @ desc_embedding.T).item())
        # Signal 3: Citizen description vs selected category prompts (CLIP text space)
        desc_prompt_sims = (desc_embedding @ self._prompt_embeddings.T).squeeze(0).tolist()

        inference_ms = (time.perf_counter() - start_time) * 1000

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


def is_model_loaded() -> bool:
    return _analyzer is not None
