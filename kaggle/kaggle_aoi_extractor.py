"""Standalone Kaggle / workstation script for large AOI extraction with TerraSQL vision engine.

Can be run locally or on Kaggle Free GPU (T4 / P100) with zero external setup.
Outputs a georeferenced binary mask GeoTIFF and detections JSON.
"""

from __future__ import annotations
import argparse
import sys
from pathlib import Path

# Add project root to path if running within repository
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.vision.tiled_inference import TiledInferenceEngine


def main() -> None:
    parser = argparse.ArgumentParser(description="TerraSQL Large AOI Vision Extractor")
    parser.add_argument("--image_path", type=str, required=True, help="Path to input aerial GeoTIFF")
    parser.add_argument("--prompt", type=str, required=True, help="Target feature prompt, e.g. 'storage tank'")
    parser.add_argument("--output_dir", type=str, default="./outputs", help="Output directory for mask and metadata")
    parser.add_argument("--tile_size", type=int, default=1024, help="Tile size in pixels")
    parser.add_argument("--overlap", type=int, default=128, help="Tile overlap in pixels")
    parser.add_argument("--box_threshold", type=float, default=0.18, help="GroundingDINO box threshold")
    parser.add_argument("--min_score", type=float, default=0.25, help="Minimum final fused confidence score")
    parser.add_argument("--device", type=str, default="auto", help="Compute device ('cuda', 'cpu', or 'auto')")

    args = parser.parse_args()

    engine = TiledInferenceEngine(
        device=args.device,
        use_fp16=True,
        tile_size=args.tile_size,
        overlap=args.overlap,
    )

    print(f"[KaggleExtractor] Processing {args.image_path} with prompt '{args.prompt}'...")
    result = engine.run_on_geotiff(
        geotiff_path=args.image_path,
        target_label=args.prompt,
        output_dir=args.output_dir,
        box_threshold=args.box_threshold,
        min_final_score=args.min_score,
    )

    print(f"[KaggleExtractor] Complete. Detections: {result['detections_count']}")
    print(f"[KaggleExtractor] Mask GeoTIFF: {result['mask_path']}")
    print(f"[KaggleExtractor] Detections JSON: {result['json_path']}")


if __name__ == "__main__":
    main()
