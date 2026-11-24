from __future__ import annotations
from enum import Enum
from pathlib import Path
from typing import Dict, List, Any, Optional
import numpy as np
import torch
from PIL import Image
from torchvision.ops import nms

from src.vision.vram_manager import free_vram, resolve_device
from src.vision.gdino_sam_detector import GroundingDINORunner, SAMRunner
from src.vision.remoteclip_scorer import RemoteCLIPScorer, DEFAULT_NEGATIVES


class ExtractionMode(str, Enum):
    REMOTECLIP_SLIDING = "remoteclip_sliding"
    GDINO_SAM = "gdino_sam"
    TERRASQL_HYBRID = "terrasql_hybrid"


class HybridExtractor:
    """Unified Open-Vocabulary Vision Extractor supporting 3 ablation modes.
    
    1. remoteclip_sliding: Multi-scale sliding window patches scored by RemoteCLIP.
    2. gdino_sam: GroundingDINO proposals segmented by SAM (no CLIP reranking).
    3. terrasql_hybrid: GroundingDINO proposals + SAM masks + RemoteCLIP dual-crop aerial
       reranking with score fusion S_final = 0.4 * S_GDINO + 0.6 * P_RemoteCLIP.
    
    Strictly adheres to sequential VRAM offloading so models are never co-resident on GPU.
    """

    def __init__(
        self,
        gdino_model_id: str = "IDEA-Research/grounding-dino-base",
        sam_model_id: str = "facebook/sam-vit-base",
        remoteclip_variant: str = "ViT-L-14",
        checkpoint_dir: str | Path = "./checkpoints",
        device: str = "auto",
        use_fp16: bool = True,
        sequential_offload: bool = True,
    ) -> None:
        self.device = resolve_device(device)
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.sequential_offload = sequential_offload
        self.checkpoint_dir = Path(checkpoint_dir)

        self.gdino = GroundingDINORunner(model_id=gdino_model_id, device=self.device, use_fp16=self.use_fp16)
        self.sam = SAMRunner(model_id=sam_model_id, device=self.device, use_fp16=self.use_fp16)
        self.remoteclip = RemoteCLIPScorer(
            model_name=remoteclip_variant,
            checkpoint_dir=self.checkpoint_dir,
            device=self.device,
            use_fp16=self.use_fp16,
        )

    def extract(
        self,
        image: Image.Image,
        target_label: str,
        mode: ExtractionMode | str = ExtractionMode.TERRASQL_HYBRID,
        box_threshold: float = 0.18,
        text_threshold: float = 0.18,
        min_final_score: float = 0.25,
        negatives: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Run extraction on an image using the specified open-vocabulary mode."""
        mode_val = ExtractionMode(mode) if isinstance(mode, str) else mode

        if mode_val == ExtractionMode.REMOTECLIP_SLIDING:
            return self._extract_remoteclip_sliding(
                image=image,
                target_label=target_label,
                score_threshold=min_final_score,
                negatives=negatives,
            )
        elif mode_val == ExtractionMode.GDINO_SAM:
            return self._extract_gdino_sam(
                image=image,
                target_label=target_label,
                box_threshold=box_threshold,
                text_threshold=text_threshold,
                min_score=min_final_score,
            )
        elif mode_val == ExtractionMode.TERRASQL_HYBRID:
            return self._extract_terrasql_hybrid(
                image=image,
                target_label=target_label,
                box_threshold=box_threshold,
                text_threshold=text_threshold,
                min_final_score=min_final_score,
                negatives=negatives,
            )
        else:
            raise ValueError(f"Unsupported extraction mode: {mode_val}")

    def _extract_remoteclip_sliding(
        self,
        image: Image.Image,
        target_label: str,
        score_threshold: float = 0.25,
        patch_sizes: Sequence[int] = (128, 256),
        stride_ratio: float = 0.5,
        negatives: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Ablation Baseline: Generate sliding window candidate boxes and score with RemoteCLIP."""
        w, h = image.size
        candidate_boxes = []

        for psize in patch_sizes:
            if psize > min(w, h):
                continue
            stride = max(32, int(psize * stride_ratio))
            for y in range(0, h - psize + 1, stride):
                for x in range(0, w - psize + 1, stride):
                    candidate_boxes.append((float(x), float(y), float(x + psize), float(y + psize)))

        if not candidate_boxes:
            candidate_boxes = [(0.0, 0.0, float(w), float(h))]

        try:
            probs = self.remoteclip.score_candidates(
                image=image,
                target_label=target_label,
                boxes_xyxy=candidate_boxes,
                masks=None,
                negatives=negatives,
            )
        finally:
            if self.sequential_offload:
                self.remoteclip.unload()

        results: List[Dict[str, Any]] = []
        for box, prob in zip(candidate_boxes, probs):
            if prob >= score_threshold:
                mask = np.zeros((h, w), dtype=bool)
                x1, y1, x2, y2 = [int(v) for v in box]
                mask[y1:y2, x1:x2] = True
                results.append({
                    "box": list(box),
                    "mask": mask,
                    "score": float(prob),
                    "gdino_score": float(prob),
                    "sam_iou": 1.0,
                    "remoteclip_prob": float(prob),
                })

        if results:
            boxes_tensor = torch.tensor([r["box"] for r in results], dtype=torch.float32)
            scores_tensor = torch.tensor([r["score"] for r in results], dtype=torch.float32)
            keep = nms(boxes_tensor, scores_tensor, iou_threshold=0.4).tolist()
            results = [results[i] for i in keep]

        return results

    def _extract_gdino_sam(
        self,
        image: Image.Image,
        target_label: str,
        box_threshold: float = 0.18,
        text_threshold: float = 0.18,
        min_score: float = 0.25,
    ) -> List[Dict[str, Any]]:
        """Ablation Baseline: Propose boxes with GroundingDINO and segment with SAM (no CLIP)."""
        # Stage 1: GroundingDINO
        try:
            dino_preds = self.gdino.predict_boxes(
                image=image,
                target_label=target_label,
                box_threshold=box_threshold,
                text_threshold=text_threshold,
            )
        finally:
            if self.sequential_offload:
                self.gdino.unload()

        if not dino_preds:
            return []

        boxes = [p["box"] for p in dino_preds]

        # Stage 2: SAM
        try:
            sam_preds = self.sam.segment_boxes(image=image, boxes=boxes)
        finally:
            if self.sequential_offload:
                self.sam.unload()

        results: List[Dict[str, Any]] = []
        for d_pred, s_pred in zip(dino_preds, sam_preds):
            score = d_pred["gdino_score"]
            if score >= min_score:
                results.append({
                    "box": d_pred["box"],
                    "mask": s_pred["mask"],
                    "score": float(score),
                    "gdino_score": float(score),
                    "sam_iou": float(s_pred["sam_iou"]),
                    "remoteclip_prob": None,
                })

        return results

    def _extract_terrasql_hybrid(
        self,
        image: Image.Image,
        target_label: str,
        box_threshold: float = 0.18,
        text_threshold: float = 0.18,
        min_final_score: float = 0.25,
        negatives: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Flagship TerraSQL-OV: GDINO boxes + SAM masks + RemoteCLIP dual-crop aerial fusion."""
        # Stage 1: GroundingDINO
        try:
            dino_preds = self.gdino.predict_boxes(
                image=image,
                target_label=target_label,
                box_threshold=box_threshold,
                text_threshold=text_threshold,
            )
        finally:
            if self.sequential_offload:
                self.gdino.unload()

        if not dino_preds:
            return []

        boxes = [p["box"] for p in dino_preds]

        # Stage 2: SAM
        try:
            sam_preds = self.sam.segment_boxes(image=image, boxes=boxes)
        finally:
            if self.sequential_offload:
                self.sam.unload()

        masks = [s["mask"] for s in sam_preds]

        # Stage 3: RemoteCLIP Dual-Crop Reranker
        try:
            clip_probs = self.remoteclip.score_candidates(
                image=image,
                target_label=target_label,
                boxes_xyxy=boxes,
                masks=masks,
                negatives=negatives,
            )
        finally:
            if self.sequential_offload:
                self.remoteclip.unload()

        # Score Fusion: S_final = 0.4 * S_GDINO + 0.6 * P_RemoteCLIP
        results: List[Dict[str, Any]] = []
        for d_pred, s_pred, c_prob in zip(dino_preds, sam_preds, clip_probs):
            g_score = d_pred["gdino_score"]
            final_score = 0.4 * g_score + 0.6 * c_prob
            if final_score >= min_final_score:
                results.append({
                    "box": d_pred["box"],
                    "mask": s_pred["mask"],
                    "score": float(final_score),
                    "gdino_score": float(g_score),
                    "sam_iou": float(s_pred["sam_iou"]),
                    "remoteclip_prob": float(c_prob),
                })

        return results
