from __future__ import annotations
import hashlib
import json
from typing import Optional


DEFAULT_MODEL_SIGNATURE = "IDEA-Research/grounding-dino-base|facebook/sam-vit-base|ViT-L-14"


def normalize_class_label(label: str) -> str:
    """Normalize target class label strictly with safe singularization of plural nouns."""
    cleaned = " ".join((label or "").strip().lower().split())
    if not cleaned:
        return ""
    tokens = cleaned.split(" ")
    last = tokens[-1]
    if (
        len(last) > 3
        and last.endswith("s")
        and not last.endswith(("ss", "us", "is", "ies", "ics", "_"))
        and last.isalnum()
    ):
        tokens[-1] = last[:-1]
    elif len(last) > 4 and last.endswith("ies") and last.isalnum():
        tokens[-1] = last[:-3] + "y"
    return " ".join(tokens)


def compute_extraction_cache_hash(
    aoi_id: str,
    class_label: str,
    extraction_mode: str = "terrasql_hybrid",
    cleaning_mode: str = "python_morph",
    imagery_id: str = "",
    model_signature: str = DEFAULT_MODEL_SIGNATURE,
    box_threshold: float = 0.12,
    text_threshold: float = 0.12,
    min_score: float = 0.22,
    negatives_signature: str = "default",
    simplify_tol: float = 1.0,
    min_area_sqm: float = 15.0,
    global_nms_iou: float = 0.35,
) -> str:
    """Compute a deterministic cache identity hash covering data, models, thresholds, and cleaning config."""
    payload = {
        "aoi_id": (aoi_id or "").strip(),
        "class_label": normalize_class_label(class_label),
        "extraction_mode": (extraction_mode or "terrasql_hybrid").strip().lower(),
        "cleaning_mode": (cleaning_mode or "python_morph").strip().lower(),
        "imagery_id": (imagery_id or "").strip(),
        "model_signature": (model_signature or DEFAULT_MODEL_SIGNATURE).strip(),
        "box_threshold": round(float(box_threshold), 4),
        "text_threshold": round(float(text_threshold), 4),
        "min_score": round(float(min_score), 4),
        "negatives_signature": negatives_signature,
    }
    if round(float(simplify_tol), 4) != 1.0:
        payload["simplify_tol"] = round(float(simplify_tol), 4)
    if round(float(min_area_sqm), 2) != 15.0:
        payload["min_area_sqm"] = round(float(min_area_sqm), 2)
    if round(float(global_nms_iou), 4) != 0.35:
        payload["global_nms_iou"] = round(float(global_nms_iou), 4)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
