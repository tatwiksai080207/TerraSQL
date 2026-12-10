from __future__ import annotations
from pathlib import Path
from typing import List, Tuple, Sequence
import numpy as np
import torch
import open_clip
from PIL import Image
from huggingface_hub import hf_hub_download
from src.vision.vram_manager import free_vram

DEFAULT_NEGATIVES = [
    "bare soil and dirt",
    "trees and green vegetation",
    "water surface",
    "empty road pavement",
    "residential rooftops",
    "unstructured background",
]

PROMPT_TEMPLATES = [
    "a satellite image of {}",
    "an overhead aerial view of {}",
    "remote sensing imagery showing {}",
]


class RemoteCLIPScorer:
    """RemoteCLIP ViT-L-14 dual-crop scorer with sequential FP16 offload.
    
    Evaluates aerial visual features using dual crops (tight crop with mask dimming
    plus 1.5x context crop) against remote sensing text prompt ensembles and aerial
    negative categories.
    """

    def __init__(
        self,
        model_name: str = "ViT-L-14",
        checkpoint_dir: str | Path = "./checkpoints",
        device: str = "cuda",
        use_fp16: bool = True,
        batch_size: int = 8,
    ) -> None:
        self.device = device if (device == "cpu" or torch.cuda.is_available()) else "cpu"
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.batch_size = batch_size
        self.model_name = model_name
        self.checkpoint_dir = Path(checkpoint_dir)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        
        self.ckpt_path = hf_hub_download(
            repo_id="chendelong/RemoteCLIP",
            filename=f"RemoteCLIP-{model_name}.pt",
            cache_dir=str(self.checkpoint_dir),
        )
        self.model: torch.nn.Module | None = None
        self.preprocess = None
        self.tokenizer = open_clip.get_tokenizer(model_name)

    def load(self) -> None:
        """Load RemoteCLIP model into memory and move to target device."""
        if self.model is not None:
            return
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(self.model_name)
        state = torch.load(self.ckpt_path, map_location="cpu", weights_only=True)
        self.model.load_state_dict(state)
        dtype = torch.float16 if self.use_fp16 else torch.float32
        self.model = self.model.to(device=self.device, dtype=dtype).eval()

    def unload(self) -> None:
        """Completely unload RemoteCLIP weights from GPU to CPU and free VRAM."""
        if self.model is not None:
            del self.model
            self.model = None
            self.preprocess = None
            free_vram()

    @torch.no_grad()
    def _encode_prompt_ensemble(self, class_labels: List[str]) -> torch.Tensor:
        """Encode class labels using an ensemble of remote sensing prompt templates."""
        embs = []
        for label in class_labels:
            prompts = [tpl.format(label) for tpl in PROMPT_TEMPLATES]
            tokens = self.tokenizer(prompts).to(self.device)
            with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
                feat = self.model.encode_text(tokens).float()
            feat = feat / feat.norm(dim=-1, keepdim=True)
            mean_feat = feat.mean(dim=0)
            embs.append(mean_feat / mean_feat.norm(dim=-1, keepdim=True))
        return torch.stack(embs, dim=0)

    @staticmethod
    def _extract_dual_crops(
        image: Image.Image,
        box_xyxy: Sequence[float],
        mask: np.ndarray | None = None,
        context_scale: float = 1.5,
    ) -> Tuple[Image.Image, Image.Image]:
        """Extract tight crop with mask dimming and expanded context crop."""
        w, h = image.size
        x1, y1, x2, y2 = [int(round(v)) for v in box_xyxy]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, max(x1 + 2, x2)), min(h, max(y1 + 2, y2))

        tight_arr = np.array(image.crop((x1, y1, x2, y2))).copy()
        if mask is not None and mask.shape[0] >= y2 and mask.shape[1] >= x2:
            sub_mask = mask[y1:y2, x1:x2]
            if sub_mask.shape[:2] == tight_arr.shape[:2]:
                tight_arr[~sub_mask] = (tight_arr[~sub_mask] * 0.25).astype(np.uint8)
        tight_crop = Image.fromarray(tight_arr)

        bw, bh = x2 - x1, y2 - y1
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        cw, ch = bw * context_scale, bh * context_scale
        cx1, cy1 = max(0, int(cx - cw / 2)), max(0, int(cy - ch / 2))
        cx2, cy2 = min(w, int(cx + cw / 2)), min(h, int(cy + ch / 2))
        context_crop = image.crop((cx1, cy1, max(cx1 + 2, cx2), max(cy1 + 2, cy2)))
        return tight_crop, context_crop

    @torch.no_grad()
    def score_candidates(
        self,
        image: Image.Image,
        target_label: str,
        boxes_xyxy: List[Sequence[float]],
        masks: List[np.ndarray] | None = None,
        negatives: List[str] | None = None,
    ) -> List[float]:
        """Score candidate detections using dual-crop aerial feature fusion against prompt ensemble."""
        if not boxes_xyxy:
            return []
        self.load()
        lbl_low = target_label.lower()
        is_building_query = any(k in lbl_low for k in ("building", "warehouse", "shed", "factory", "roof", "house"))
        neg_list = [
            n for n in (negatives or DEFAULT_NEGATIVES)
            if lbl_low not in n.lower() and not (is_building_query and "rooftop" in n.lower())
        ]
        text_embs = self._encode_prompt_ensemble([target_label] + neg_list)
        all_probs: List[float] = []

        for start in range(0, len(boxes_xyxy), self.batch_size):
            end = min(start + self.batch_size, len(boxes_xyxy))
            tight_list, ctx_list = [], []
            for idx in range(start, end):
                m = masks[idx] if masks is not None and idx < len(masks) else None
                t_img, c_img = self._extract_dual_crops(image, boxes_xyxy[idx], m)
                tight_list.append(self.preprocess(t_img))
                ctx_list.append(self.preprocess(c_img))

            dtype = torch.float16 if self.use_fp16 else torch.float32
            t_batch = torch.stack(tight_list).to(device=self.device, dtype=dtype)
            c_batch = torch.stack(ctx_list).to(device=self.device, dtype=dtype)

            with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
                f_t = self.model.encode_image(t_batch).float()
                f_c = self.model.encode_image(c_batch).float()
            f_t = f_t / f_t.norm(dim=-1, keepdim=True)
            f_c = f_c / f_c.norm(dim=-1, keepdim=True)
            f_fused = 0.6 * f_t + 0.4 * f_c
            f_fused = f_fused / f_fused.norm(dim=-1, keepdim=True)
            probs = (25.0 * (f_fused @ text_embs.T)).softmax(dim=-1)[:, 0]
            all_probs.extend(probs.cpu().tolist())

        return all_probs
