from __future__ import annotations
from typing import Dict, List, Any
import numpy as np
import torch
from PIL import Image
from transformers import (
    AutoProcessor,
    AutoModelForZeroShotObjectDetection,
    SamModel,
    SamProcessor,
)
from torchvision.ops import nms
from src.vision.vram_manager import free_vram


class GroundingDINORunner:
    """Decoupled GroundingDINO detector running in FP16 with sequential unloading."""

    def __init__(
        self,
        model_id: str = "IDEA-Research/grounding-dino-base",
        device: str = "cuda",
        use_fp16: bool = True,
    ) -> None:
        self.model_id = model_id
        self.device = device if (device == "cpu" or torch.cuda.is_available()) else "cpu"
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.processor: AutoProcessor | None = None
        self.model: AutoModelForZeroShotObjectDetection | None = None

    def load(self) -> None:
        """Load GroundingDINO processor and weights into target device in FP16."""
        if self.model is not None:
            return
        self.processor = AutoProcessor.from_pretrained(self.model_id)
        dtype = torch.float16 if self.use_fp16 else torch.float32
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(
            self.model_id, torch_dtype=dtype
        ).to(self.device).eval()

    def unload(self) -> None:
        """Completely unload GroundingDINO weights from GPU to CPU and release VRAM."""
        if self.model is not None:
            del self.model
            self.model = None
            self.processor = None
            free_vram()

    @torch.no_grad()
    def predict_boxes(
        self,
        image: Image.Image,
        target_label: str,
        box_threshold: float = 0.18,
        text_threshold: float = 0.18,
        nms_iou: float = 0.5,
        max_boxes: int = 48,
        max_box_area_ratio: float = 0.45,
        min_box_px: float = 8.0,
    ) -> List[Dict[str, Any]]:
        """Predict bounding boxes for target label.
        
        Requires lowercase prompt ending with a period per GroundingDINO spec.
        Filters out image-spanning background boxes and sub-pixel noise prior to NMS.
        """
        self.load()
        rgb = image.convert("RGB")
        # CRITICAL: GroundingDINO requires lowercase text ending with a period
        prompt = target_label.strip().lower()
        if not prompt.endswith("."):
            prompt += "."

        inputs = self.processor(images=rgb, text=prompt, return_tensors="pt").to(self.device)
        with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
            outputs = self.model(**inputs)

        post_kwargs = {
            "outputs": outputs,
            "input_ids": inputs.input_ids,
            "target_sizes": [rgb.size[::-1]],
        }
        try:
            res = self.processor.post_process_grounded_object_detection(
                **post_kwargs, threshold=box_threshold, text_threshold=text_threshold
            )[0]
        except TypeError:
            res = self.processor.post_process_grounded_object_detection(
                **post_kwargs, box_threshold=box_threshold, text_threshold=text_threshold
            )[0]

        boxes, scores = res["boxes"], res["scores"]
        if len(boxes) == 0:
            return []

        # Drop whole-tile boxes and tiny noise fragments before NMS
        img_w, img_h = rgb.size
        tile_area = float(img_w * img_h)
        widths = boxes[:, 2] - boxes[:, 0]
        heights = boxes[:, 3] - boxes[:, 1]
        areas = widths * heights
        valid_mask = (
            (areas <= max_box_area_ratio * tile_area)
            & (widths >= min_box_px)
            & (heights >= min_box_px)
        )
        boxes = boxes[valid_mask]
        scores = scores[valid_mask]
        if len(boxes) == 0:
            return []

        keep = nms(boxes.float(), scores.float(), nms_iou)[:max_boxes]
        return [
            {"box": boxes[i].float().cpu().tolist(), "gdino_score": float(scores[i].item())}
            for i in keep
        ]


class SAMRunner:
    """Decoupled Segment Anything (SAM) runner with chunked FP16 inference."""

    def __init__(
        self,
        model_id: str = "facebook/sam-vit-base",
        device: str = "cuda",
        use_fp16: bool = True,
        chunk_size: int = 8,
    ) -> None:
        self.model_id = model_id
        self.device = device if (device == "cpu" or torch.cuda.is_available()) else "cpu"
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.chunk_size = chunk_size
        self.processor: SamProcessor | None = None
        self.model: SamModel | None = None

    def load(self) -> None:
        """Load SAM processor and model into target device in FP16."""
        if self.model is not None:
            return
        self.processor = SamProcessor.from_pretrained(self.model_id)
        dtype = torch.float16 if self.use_fp16 else torch.float32
        self.model = SamModel.from_pretrained(self.model_id, torch_dtype=dtype).to(self.device).eval()

    def unload(self) -> None:
        """Completely unload SAM model from GPU and release VRAM."""
        if self.model is not None:
            del self.model
            self.model = None
            self.processor = None
            free_vram()

    @torch.no_grad()
    def segment_boxes(self, image: Image.Image, boxes: List[List[float]]) -> List[Dict[str, Any]]:
        """Segment given bounding boxes using SAM with batch chunking to avoid OOM.
        
        Requires 3D nested list [chunk] -> shape (1, num_boxes, 4).
        """
        if not boxes:
            return []
        self.load()
        rgb = image.convert("RGB")
        results: List[Dict[str, Any]] = []
        for start in range(0, len(boxes), self.chunk_size):
            chunk = boxes[start : start + self.chunk_size]
            # CRITICAL: 3D nested list [chunk] -> shape (1, num_boxes, 4)
            sam_inputs = self.processor(rgb, input_boxes=[chunk], return_tensors="pt").to(self.device)
            with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
                sam_outputs = self.model(**sam_inputs)
            masks = self.processor.image_processor.post_process_masks(
                sam_outputs.pred_masks.float().cpu(),
                sam_inputs["original_sizes"].cpu(),
                sam_inputs["reshaped_input_sizes"].cpu(),
            )[0]
            iou_preds = sam_outputs.iou_scores[0].float().cpu()
            for i in range(len(chunk)):
                best_idx = int(torch.argmax(iou_preds[i]).item())
                mask_bool = (masks[i, best_idx].numpy() > 0.0)
                results.append({"mask": mask_bool, "sam_iou": float(iou_preds[i, best_idx].item())})
        return results
