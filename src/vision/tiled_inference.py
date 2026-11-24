from __future__ import annotations
import json
from pathlib import Path
from typing import Dict, List, Tuple, Any, Optional
import numpy as np
import rasterio
import torch
from PIL import Image
from torchvision.ops import nms

from src.vision.vram_manager import free_vram, resolve_device, log_vram
from src.vision.gdino_sam_detector import GroundingDINORunner, SAMRunner
from src.vision.remoteclip_scorer import RemoteCLIPScorer


class TiledInferenceEngine:
    """Decoupled 3-Pass Sequential Tiled Inference Engine for large aerial GeoTIFFs.
    
    Architecture for 4 GB VRAM:
      Pass 1: GroundingDINO on all tiles -> candidate boxes stored in RAM -> GDINO unloaded.
      Pass 2: SAM on tiles with candidates -> boolean masks stored in RAM -> SAM unloaded.
      Pass 3: RemoteCLIP aerial dual-crop reranking on candidates -> score fusion -> RemoteCLIP unloaded.
      Pass 4: CPU global coordinate projection, spatial NMS, and georeferenced GeoTIFF mask stitching.
    """

    def __init__(
        self,
        gdino_model_id: str = "IDEA-Research/grounding-dino-base",
        sam_model_id: str = "facebook/sam-vit-base",
        remoteclip_variant: str = "ViT-L-14",
        checkpoint_dir: str | Path = "./checkpoints",
        device: str = "auto",
        use_fp16: bool = True,
        tile_size: int = 1024,
        overlap: int = 128,
        sam_chunk_size: int = 8,
        remoteclip_batch_size: int = 8,
    ) -> None:
        self.device = resolve_device(device)
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.tile_size = tile_size
        self.overlap = overlap
        self.stride = tile_size - overlap
        self.checkpoint_dir = Path(checkpoint_dir)

        self.gdino = GroundingDINORunner(model_id=gdino_model_id, device=self.device, use_fp16=self.use_fp16)
        self.sam = SAMRunner(
            model_id=sam_model_id,
            device=self.device,
            use_fp16=self.use_fp16,
            chunk_size=sam_chunk_size,
        )
        self.remoteclip = RemoteCLIPScorer(
            model_name=remoteclip_variant,
            checkpoint_dir=self.checkpoint_dir,
            device=self.device,
            use_fp16=self.use_fp16,
            batch_size=remoteclip_batch_size,
        )

    def _generate_tile_coords(self, width: int, height: int) -> List[Tuple[int, int, int, int]]:
        """Generate grid tiles with specified overlap covering the entire raster."""
        coords = []
        y = 0
        while y < height:
            y2 = min(y + self.tile_size, height)
            y1 = max(0, y2 - self.tile_size) if y2 == height and height > self.tile_size else y
            x = 0
            while x < width:
                x2 = min(x + self.tile_size, width)
                x1 = max(0, x2 - self.tile_size) if x2 == width and width > self.tile_size else x
                coords.append((x1, y1, x2, y2))
                if x2 == width:
                    break
                x += self.stride
            if y2 == height:
                break
            y += self.stride
        # Deduplicate identical tiles
        unique_coords = []
        seen = set()
        for c in coords:
            if c not in seen:
                seen.add(c)
                unique_coords.append(c)
        return unique_coords

    def run_on_geotiff(
        self,
        geotiff_path: str | Path,
        target_label: str,
        output_dir: str | Path,
        box_threshold: float = 0.18,
        text_threshold: float = 0.18,
        min_final_score: float = 0.25,
        global_nms_iou: float = 0.4,
        negatives: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Execute the 4-pass sequential extraction pipeline over an input GeoTIFF."""
        geotiff_path = Path(geotiff_path)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        with rasterio.open(geotiff_path) as src:
            profile = src.profile.copy()
            full_w, full_h = src.width, src.height
            # Read 3-band RGB image
            bands = [1, 2, 3] if src.count >= 3 else [1]
            raw_data = src.read(bands)
            if src.count >= 3:
                rgb_arr = np.transpose(raw_data, (1, 2, 0))
            else:
                rgb_arr = np.repeat(raw_data[0][:, :, np.newaxis], 3, axis=2)

        full_image = Image.fromarray(rgb_arr)
        tile_coords = self._generate_tile_coords(full_w, full_h)
        print(f"[TiledInference] Sliced {full_w}x{full_h} into {len(tile_coords)} tiles of {self.tile_size}x{self.tile_size} (overlap={self.overlap}px).")

        # -------------------------------------------------------------
        # PASS 1: GroundingDINO on all tiles -> candidate boxes in RAM
        # -------------------------------------------------------------
        print("[TiledInference] Starting Pass 1: GroundingDINO candidate detection...")
        tile_detections: List[Dict[str, Any]] = []
        try:
            self.gdino.load()
            log_vram("Pass1_GDINO_Loaded")
            for t_idx, (tx1, ty1, tx2, ty2) in enumerate(tile_coords):
                tile_crop = full_image.crop((tx1, ty1, tx2, ty2))
                preds = self.gdino.predict_boxes(
                    image=tile_crop,
                    target_label=target_label,
                    box_threshold=box_threshold,
                    text_threshold=text_threshold,
                )
                if preds:
                    tile_detections.append({
                        "tile_idx": t_idx,
                        "tile_coords": (tx1, ty1, tx2, ty2),
                        "preds": preds,
                    })
        finally:
            self.gdino.unload()
            log_vram("Pass1_GDINO_Unloaded")

        total_candidate_boxes = sum(len(td["preds"]) for td in tile_detections)
        print(f"[TiledInference] Pass 1 complete: found {total_candidate_boxes} candidate boxes across {len(tile_detections)} active tiles.")

        if total_candidate_boxes == 0:
            return self._save_empty_result(geotiff_path, profile, output_dir, target_label)

        # -------------------------------------------------------------
        # PASS 2: SAM on tiles with candidates -> boolean masks in RAM
        # -------------------------------------------------------------
        print("[TiledInference] Starting Pass 2: SAM chunked mask segmentation...")
        try:
            self.sam.load()
            log_vram("Pass2_SAM_Loaded")
            for td in tile_detections:
                tx1, ty1, tx2, ty2 = td["tile_coords"]
                tile_crop = full_image.crop((tx1, ty1, tx2, ty2))
                boxes = [p["box"] for p in td["preds"]]
                sam_results = self.sam.segment_boxes(tile_crop, boxes)
                td["sam_results"] = sam_results
        finally:
            self.sam.unload()
            log_vram("Pass2_SAM_Unloaded")

        print("[TiledInference] Pass 2 complete: generated masks for all candidate boxes.")

        # -------------------------------------------------------------
        # PASS 3: RemoteCLIP dual-crop aerial reranking on candidates
        # -------------------------------------------------------------
        print("[TiledInference] Starting Pass 3: RemoteCLIP dual-crop aerial reranking...")
        try:
            self.remoteclip.load()
            log_vram("Pass3_RemoteCLIP_Loaded")
            for td in tile_detections:
                tx1, ty1, tx2, ty2 = td["tile_coords"]
                tile_crop = full_image.crop((tx1, ty1, tx2, ty2))
                boxes = [p["box"] for p in td["preds"]]
                masks = [s["mask"] for s in td["sam_results"]]
                probs = self.remoteclip.score_candidates(
                    image=tile_crop,
                    target_label=target_label,
                    boxes_xyxy=boxes,
                    masks=masks,
                    negatives=negatives,
                )
                td["remoteclip_probs"] = probs
        finally:
            self.remoteclip.unload()
            log_vram("Pass3_RemoteCLIP_Unloaded")

        print("[TiledInference] Pass 3 complete: scored candidate dual crops.")

        # -------------------------------------------------------------
        # PASS 4: Global Coordinate Projection, Spatial NMS & Mask Stitching
        # -------------------------------------------------------------
        print("[TiledInference] Starting Pass 4: Global Geo-NMS and GeoTIFF stitching...")
        all_candidates: List[Dict[str, Any]] = []
        for td in tile_detections:
            tx1, ty1, tx2, ty2 = td["tile_coords"]
            for pred, sam_res, c_prob in zip(td["preds"], td["sam_results"], td["remoteclip_probs"]):
                g_score = pred["gdino_score"]
                final_score = 0.4 * g_score + 0.6 * c_prob
                if final_score < min_final_score:
                    continue

                bx1, by1, bx2, by2 = pred["box"]
                gx1 = bx1 + tx1
                gy1 = by1 + ty1
                gx2 = bx2 + tx1
                gy2 = by2 + ty1

                all_candidates.append({
                    "global_box": [gx1, gy1, gx2, gy2],
                    "tile_box": pred["box"],
                    "tile_coords": (tx1, ty1, tx2, ty2),
                    "mask": sam_res["mask"],
                    "score": float(final_score),
                    "gdino_score": float(g_score),
                    "sam_iou": float(sam_res["sam_iou"]),
                    "remoteclip_prob": float(c_prob),
                })

        if not all_candidates:
            return self._save_empty_result(geotiff_path, profile, output_dir, target_label)

        # Global NMS across overlapping tile borders
        boxes_tensor = torch.tensor([c["global_box"] for c in all_candidates], dtype=torch.float32)
        scores_tensor = torch.tensor([c["score"] for c in all_candidates], dtype=torch.float32)
        keep_indices = nms(boxes_tensor, scores_tensor, iou_threshold=global_nms_iou).tolist()
        surviving = [all_candidates[i] for i in keep_indices]

        # Stitch full georeferenced binary mask
        full_mask = np.zeros((full_h, full_w), dtype=np.uint8)
        detections_meta: List[Dict[str, Any]] = []

        for det in surviving:
            tx1, ty1, tx2, ty2 = det["tile_coords"]
            m = det["mask"]
            mh, mw = m.shape
            # Paste into full mask with logical OR
            sub_target = full_mask[ty1 : ty1 + mh, tx1 : tx1 + mw]
            sub_target[m] = 255

            detections_meta.append({
                "box": [round(v, 2) for v in det["global_box"]],
                "score": round(det["score"], 4),
                "gdino_score": round(det["gdino_score"], 4),
                "sam_iou": round(det["sam_iou"], 4),
                "remoteclip_prob": round(det["remoteclip_prob"], 4),
                "label": target_label,
            })

        # Save georeferenced binary mask GeoTIFF
        mask_filename = f"{geotiff_path.stem}_{target_label.replace(' ', '_')}_mask.tif"
        mask_out_path = output_dir / mask_filename
        profile.update(
            dtype=rasterio.uint8,
            count=1,
            nodata=0,
        )
        with rasterio.open(mask_out_path, "w", **profile) as dst:
            dst.write(full_mask, 1)

        # Save JSON detections
        json_filename = f"{geotiff_path.stem}_{target_label.replace(' ', '_')}_detections.json"
        json_out_path = output_dir / json_filename
        meta_payload = {
            "source_geotiff": str(geotiff_path),
            "target_label": target_label,
            "crs": str(profile["crs"]),
            "bounds": [profile["transform"] * (0, 0), profile["transform"] * (full_w, full_h)],
            "detections_count": len(detections_meta),
            "detections": detections_meta,
        }
        with open(json_out_path, "w", encoding="utf-8") as f:
            json.dump(meta_payload, f, indent=2)

        print(f"[TiledInference] Successfully stitched {len(surviving)} detections to {mask_out_path}")
        return {
            "mask_path": str(mask_out_path),
            "json_path": str(json_out_path),
            "detections_count": len(surviving),
            "detections": detections_meta,
        }

    def _save_empty_result(
        self,
        geotiff_path: Path,
        profile: Dict[str, Any],
        output_dir: Path,
        target_label: str,
    ) -> Dict[str, Any]:
        """Save zero-detection mask and JSON metadata."""
        mask_filename = f"{geotiff_path.stem}_{target_label.replace(' ', '_')}_mask.tif"
        mask_out_path = output_dir / mask_filename
        profile.update(dtype=rasterio.uint8, count=1, nodata=0)
        with rasterio.open(mask_out_path, "w", **profile) as dst:
            dst.write(np.zeros((profile["height"], profile["width"]), dtype=np.uint8), 1)

        json_filename = f"{geotiff_path.stem}_{target_label.replace(' ', '_')}_detections.json"
        json_out_path = output_dir / json_filename
        with open(json_out_path, "w", encoding="utf-8") as f:
            json.dump({
                "source_geotiff": str(geotiff_path),
                "target_label": target_label,
                "crs": str(profile["crs"]),
                "detections_count": 0,
                "detections": [],
            }, f, indent=2)

        return {
            "mask_path": str(mask_out_path),
            "json_path": str(json_out_path),
            "detections_count": 0,
            "detections": [],
        }
