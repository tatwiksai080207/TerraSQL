from __future__ import annotations
import sys
from pathlib import Path
import numpy as np
import pytest
import rasterio
import torch
from PIL import Image
import matplotlib.pyplot as plt
import matplotlib.patches as patches

# Ensure project root is in python path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.vision.vram_manager import free_vram
from src.vision.remoteclip_scorer import RemoteCLIPScorer, DEFAULT_NEGATIVES
from src.vision.gdino_sam_detector import GroundingDINORunner, SAMRunner
from src.vision.hybrid_extractor import HybridExtractor, ExtractionMode


def test_sequential_vram_lifecycle():
    """Verify flagship models run sequentially on RTX 3050 without exceeding 3.5 GB VRAM."""
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
        free_vram()

    # Create dummy 512x512 aerial crop
    dummy_img = Image.fromarray(np.random.randint(50, 200, (512, 512, 3), dtype=np.uint8))

    # Stage 1: GroundingDINO
    gdino = GroundingDINORunner(device=device, use_fp16=True)
    gdino.load()
    boxes = gdino.predict_boxes(dummy_img, "storage tank", box_threshold=0.2)
    gdino.unload()

    if device == "cuda":
        vram_after_gdino = torch.cuda.memory_allocated() / (1024**2)
        print(f"\nVRAM after GDINO unload: {vram_after_gdino:.1f} MB")
        assert vram_after_gdino < 500, f"VRAM not properly released after GDINO: {vram_after_gdino} MB"

    # Stage 2: SAM
    test_boxes = [[100.0, 100.0, 200.0, 200.0], [250.0, 250.0, 350.0, 350.0]]
    sam = SAMRunner(device=device, use_fp16=True, chunk_size=8)
    sam.load()
    sam_results = sam.segment_boxes(dummy_img, test_boxes)
    sam.unload()

    assert len(sam_results) == 2
    assert "mask" in sam_results[0]
    assert sam_results[0]["mask"].shape == (512, 512)

    if device == "cuda":
        vram_after_sam = torch.cuda.memory_allocated() / (1024**2)
        print(f"VRAM after SAM unload: {vram_after_sam:.1f} MB")
        assert vram_after_sam < 500, f"VRAM not properly released after SAM: {vram_after_sam} MB"

    # Stage 3: RemoteCLIP
    scorer = RemoteCLIPScorer(device=device, use_fp16=True, batch_size=8)
    scorer.load()
    masks = [r["mask"] for r in sam_results]
    probs = scorer.score_candidates(dummy_img, "storage tank", test_boxes, masks)
    scorer.unload()

    assert len(probs) == 2
    for p in probs:
        assert 0.0 <= p <= 1.0

    if device == "cuda":
        peak_vram = torch.cuda.max_memory_allocated()
        peak_gb = peak_vram / (1024**3)
        print(f"Peak VRAM throughout sequential pipeline: {peak_gb:.2f} GB")
        # Strict rule: peak VRAM must be under 3.5 GB for RTX 3050 4GB
        assert peak_vram < 3.5 * (1024**3), f"Peak VRAM exceeded 3.5 GB limit: {peak_gb:.2f} GB"


def test_remoteclip_scoring_and_negatives():
    """Verify RemoteCLIP reranking produces valid probabilities and suppresses background noise."""
    device = "cuda" if torch.cuda.is_available() else "cpu"
    scorer = RemoteCLIPScorer(device=device, use_fp16=True)

    # Synthetic negative: uniform green vegetation patch
    green_arr = np.zeros((300, 300, 3), dtype=np.uint8)
    green_arr[:, :, 1] = 160  # Pure green
    green_arr[:, :, 0] = 30
    green_arr[:, :, 2] = 30
    green_img = Image.fromarray(green_arr)

    # Score green patch against 'storage tank'
    probs = scorer.score_candidates(
        image=green_img,
        target_label="storage tank",
        boxes_xyxy=[(50.0, 50.0, 250.0, 250.0)],
        negatives=DEFAULT_NEGATIVES,
    )
    scorer.unload()

    assert len(probs) == 1
    assert 0.0 <= probs[0] <= 1.0
    # A pure green lawn should have low probability for 'storage tank' vs vegetation negative
    print(f"Green background tank probability: {probs[0]:.4f}")
    assert probs[0] < 0.35, f"Background green not suppressed by RemoteCLIP: {probs[0]}"


def test_hybrid_extractor_modes():
    """Verify HybridExtractor runs and validates both gdino_sam and terrasql_hybrid modes."""
    device = "cuda" if torch.cuda.is_available() else "cpu"
    extractor = HybridExtractor(device=device, use_fp16=True, sequential_offload=True)

    dummy_img = Image.fromarray(np.random.randint(80, 180, (400, 400, 3), dtype=np.uint8))

    # Test gdino_sam mode
    preds_gdino = extractor.extract(
        image=dummy_img,
        target_label="storage tank",
        mode=ExtractionMode.GDINO_SAM,
        box_threshold=0.5,
    )
    assert isinstance(preds_gdino, list)

    # Test terrasql_hybrid mode
    preds_hybrid = extractor.extract(
        image=dummy_img,
        target_label="storage tank",
        mode=ExtractionMode.TERRASQL_HYBRID,
        box_threshold=0.5,
    )
    assert isinstance(preds_hybrid, list)


def test_end_to_end_houston_tanks_crop():
    """Verify sequential hybrid extractor on a real Houston Ship Channel crop and export overlay."""
    geotiff_path = Path("data/aois/houston_tanks.tif")
    assert geotiff_path.exists(), f"Missing required GeoTIFF: {geotiff_path}"

    with rasterio.open(geotiff_path) as src:
        # Crop a 1024x1024 patch from the center of Houston Ship Channel
        cx, cy = src.width // 2, src.height // 2
        w, h = 1024, 1024
        x1 = max(0, cx - w // 2)
        y1 = max(0, cy - h // 2)
        window = rasterio.windows.Window(x1, y1, w, h)
        raw_crop = src.read([1, 2, 3], window=window)
        rgb_arr = np.transpose(raw_crop, (1, 2, 0))

    crop_img = Image.fromarray(rgb_arr)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    extractor = HybridExtractor(device=device, use_fp16=True, sequential_offload=True)

    detections = extractor.extract(
        image=crop_img,
        target_label="storage tank",
        mode=ExtractionMode.TERRASQL_HYBRID,
        box_threshold=0.18,
        text_threshold=0.18,
        min_final_score=0.20,
    )

    print(f"\nHouston crop: detected {len(detections)} storage tanks.")
    if detections:
        top_det = detections[0]
        print(f"Top detection: score={top_det['score']:.3f}, GDINO={top_det['gdino_score']:.3f}, RemoteCLIP={top_det['remoteclip_prob']:.3f}, SAM IoU={top_det['sam_iou']:.3f}")
        assert 0.0 <= top_det["score"] <= 1.0
        assert top_det["mask"].shape == (h, w)

    # Generate and save visual verification overlay PNG
    out_dir = Path("outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    overlay_path = out_dir / "phase2_verification_overlay.png"

    fig, ax = plt.subplots(1, 1, figsize=(10, 10))
    ax.imshow(crop_img)

    # Color overlay for segmented masks
    colored_mask = np.zeros((*crop_img.size[::-1], 4), dtype=np.float32)
    for det in detections:
        m = det["mask"]
        # Cyan mask with 40% transparency
        colored_mask[m] = [0.0, 0.85, 1.0, 0.45]

        # Draw bounding box
        bx1, by1, bx2, by2 = det["box"]
        rect = patches.Rectangle(
            (bx1, by1),
            bx2 - bx1,
            by2 - by1,
            linewidth=2,
            edgecolor="#FF3366",
            facecolor="none",
        )
        ax.add_patch(rect)
        ax.text(
            bx1,
            max(0, by1 - 5),
            f"Tank: {det['score']:.2f}",
            color="white",
            fontsize=9,
            weight="bold",
            bbox=dict(facecolor="#FF3366", alpha=0.8, edgecolor="none", pad=1.5),
        )

    ax.imshow(colored_mask)
    ax.set_title(f"TerraSQL Phase 2 Verification: Houston Tanks Crop ({len(detections)} Detections)", fontsize=13, weight="bold")
    ax.axis("off")
    plt.tight_layout()
    plt.savefig(overlay_path, dpi=200, bbox_inches="tight")
    plt.close()

    assert overlay_path.exists(), f"Failed to generate verification overlay: {overlay_path}"
    print(f"Saved visual verification overlay to: {overlay_path}")
