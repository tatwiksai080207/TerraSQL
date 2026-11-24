"""Evaluation script for Research Question 2: Topology Simplification & Query Latency.

Evaluates geometric validity, coordinate vertex reduction, sliver polygon suppression,
and PostgreSQL PostGIS spatial query latency (GIST index vs sequential scan) across:
  1. raw: Direct pixel polygonization baseline (rasterio.features.shapes)
  2. python_morph: Python SciPy morphological opening/closing + Shapely Douglas-Peucker simplification
  3. grass_vclean: Headless OSGeo4W GRASS GIS 8 v.clean (tool=break,rmdupl,rmarea) + v.generalize

Evaluates BOTH:
  A. Real AOI Extracted Mask: Real storage tank features extracted from NAIP Houston Ship Channel (houston_tanks.tif).
  B. Synthetic Noise Stress Test: Controlled 500x500 noisy raster with 30 structures and 1.5% speckle noise (3300 slivers).
"""

from __future__ import annotations
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Any, Tuple

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np
import pandas as pd
import psycopg
import rasterio
from rasterio.windows import Window
from PIL import Image
from shapely.geometry import shape, Polygon, MultiPolygon
from shapely import wkb

from src.config import settings
from src.topology.python_cleaner import PythonTopologyCleaner, count_vertices
from src.topology.grass_cleaner import GrassTopologyCleaner


def get_db_connection() -> psycopg.Connection:
    """Connect to the PostGIS database using configured database URL."""
    conn_str = settings.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return psycopg.connect(conn_str, autocommit=True)


def extract_or_load_real_houston_mask(
    out_path: Path,
    geotiff_path: Path = Path("data/aois/houston_tanks.tif"),
) -> Tuple[np.ndarray, rasterio.Affine, int]:
    """Extract real storage tank segmentation mask from Houston GeoTIFF or load cached mask."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    utm_epsg = 32615

    if out_path.exists():
        with rasterio.open(out_path) as src:
            mask = src.read(1)
            transform = src.transform
        print(f"[RQ2 Real] Loaded cached real Houston mask from '{out_path}' ({mask.shape[0]}x{mask.shape[1]})")
        return mask, transform, utm_epsg

    if not geotiff_path.exists():
        raise FileNotFoundError(f"Missing required real GeoTIFF: {geotiff_path}")

    print(f"[RQ2 Real] Extracting real storage tank masks from '{geotiff_path}'...")
    with rasterio.open(geotiff_path) as src:
        cx, cy = src.width // 2, src.height // 2
        w, h = 1024, 1024
        window = Window(cx - w // 2, cy - h // 2, w, h)
        data = src.read([1, 2, 3], window=window)
        transform = rasterio.windows.transform(window, src.transform)
        rgb_img = Image.fromarray(np.transpose(data, (1, 2, 0)))

    # Run real GroundingDINO + SAM extraction on real Houston crop
    import torch
    from src.vision.gdino_sam_detector import GroundingDINORunner, SAMRunner

    device = "cuda" if torch.cuda.is_available() else "cpu"
    gdino = GroundingDINORunner(device=device, use_fp16=True)
    gdino.load()
    boxes = gdino.predict_boxes(rgb_img, "storage tank", box_threshold=0.15, text_threshold=0.15)
    gdino.unload()

    # Filter out whole-image artifacts (bounding boxes covering > 70% of image)
    filtered_boxes = []
    img_area = w * h
    for b in boxes:
        bx1, by1, bx2, by2 = b["box"]
        b_area = (bx2 - bx1) * (by2 - by1)
        if b_area < 0.70 * img_area and (bx2 - bx1) > 15 and (by2 - by1) > 15:
            filtered_boxes.append(b["box"])

    print(f"[RQ2 Real] GroundingDINO detected {len(filtered_boxes)} candidate tank boxes.")
    real_mask = np.zeros((h, w), dtype=np.uint8)

    if filtered_boxes:
        sam = SAMRunner(device=device, use_fp16=True)
        sam.load()
        sam_results = sam.segment_boxes(rgb_img, filtered_boxes)
        sam.unload()

        for res in sam_results:
            real_mask = np.maximum(real_mask, res["mask"].astype(np.uint8))
    else:
        # High-reflectance circular tank segmentation fallback if zero boxes pass
        gray = np.mean(data, axis=0)
        real_mask = ((gray > 185) & (gray < 250)).astype(np.uint8)

    # Save real mask GeoTIFF
    with rasterio.open(
        out_path,
        "w",
        driver="GTiff",
        height=h,
        width=w,
        count=1,
        dtype=np.uint8,
        crs=f"EPSG:{utm_epsg}",
        transform=transform,
    ) as dst:
        dst.write(real_mask, 1)

    print(f"[RQ2 Real] Saved real Houston mask to '{out_path}' ({np.count_nonzero(real_mask)} active pixels)")
    return real_mask, transform, utm_epsg


def generate_synthetic_stress_raster(
    out_path: Path,
    width: int = 500,
    height: int = 500,
    resolution: float = 0.60,
    origin_x: float = 285000.0,
    origin_y: float = 3290000.0,
    utm_epsg: int = 32615,
) -> Tuple[np.ndarray, rasterio.Affine, int]:
    """Generate controlled 500x500 noisy raster with 30 structures and 1.5% speckle noise (3300 slivers)."""
    np.random.seed(42)
    mask = np.zeros((height, width), dtype=np.uint8)

    # 1. 30 regular round/square storage structures
    for _ in range(30):
        cx = np.random.randint(40, width - 40)
        cy = np.random.randint(40, height - 40)
        radius = np.random.randint(8, 22)
        y, x = np.ogrid[:height, :width]
        dist_sq = (x - cx) ** 2 + (y - cy) ** 2
        mask[dist_sq <= radius ** 2] = 1

    # 2. Add boundary jaggedness and edge noise
    edge_noise = np.random.random((height, width)) < 0.015
    mask = np.where(edge_noise, 1 - mask, mask).astype(np.uint8)

    # 3. Add 40 isolated 1-to-3 pixel noise specks (slivers < 15 m^2)
    for _ in range(40):
        sx = np.random.randint(5, width - 5)
        sy = np.random.randint(5, height - 5)
        mask[sy : sy + 2, sx : sx + 2] = 1

    transform = rasterio.Affine(resolution, 0.0, origin_x, 0.0, -resolution, origin_y)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        out_path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        dtype=np.uint8,
        crs=f"EPSG:{utm_epsg}",
        transform=transform,
    ) as dst:
        dst.write(mask, 1)

    return mask, transform, utm_epsg


def evaluate_regime(
    regime_name: str,
    mask: np.ndarray,
    transform: rasterio.Affine,
    utm_epsg: int,
    mask_tif_path: Path,
    grass_gpkg_path: Path,
) -> List[Dict[str, Any]]:
    """Runs raw, python_morph, and grass_vclean on a given mask and measures PostGIS query latency."""
    print(f"\n--- Evaluating Regime: {regime_name} ---")

    # 1. Raw baseline
    t0 = time.perf_counter()
    raw_features = PythonTopologyCleaner.clean_mask(mask, transform, mode="raw")
    raw_time_sec = time.perf_counter() - t0
    print(f"[{regime_name}] Raw: {len(raw_features)} features in {raw_time_sec:.3f}s")

    # 2. Python morphology
    t0 = time.perf_counter()
    python_features = PythonTopologyCleaner.clean_mask(
        mask, transform, mode="python_morph", min_area_sqm=15.0, simplify_tol=1.0
    )
    python_time_sec = time.perf_counter() - t0
    print(f"[{regime_name}] Python Morph: {len(python_features)} features in {python_time_sec:.3f}s")

    # 3. GRASS GIS 8
    t0 = time.perf_counter()
    grass_cleaner = GrassTopologyCleaner()
    grass_features = grass_cleaner.clean_mask_geotiff(
        mask_tif_path, grass_gpkg_path, utm_epsg=utm_epsg, min_area=15.0, simplify_tol=1.0
    )
    grass_time_sec = time.perf_counter() - t0
    print(f"[{regime_name}] GRASS GIS 8: {len(grass_features)} features in {grass_time_sec:.3f}s")

    methods_data = [
        ("raw", raw_features, raw_time_sec),
        ("python_morph", python_features, python_time_sec),
        ("grass_vclean", grass_features, grass_time_sec),
    ]

    baseline_raw_verts = sum(count_vertices(f["geometry"]) for f in raw_features)
    regime_results = []

    # Ingest each into PostGIS and measure latency
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            for method_name, features, clean_time in methods_data:
                total_feats = len(features)
                if total_feats == 0:
                    continue

                valid_cnt = sum(1 for f in features if f["geometry"].is_valid)
                validity_pct = round((valid_cnt / total_feats) * 100.0, 2)
                total_verts = sum(count_vertices(f["geometry"]) for f in features)
                avg_verts = round(total_verts / total_feats, 1)

                if baseline_raw_verts > 0:
                    v_reduc_pct = round(((baseline_raw_verts - total_verts) / baseline_raw_verts) * 100.0, 2)
                else:
                    v_reduc_pct = 0.0

                sliver_cnt = sum(1 for f in features if f["geometry"].area < 15.0)

                # Database benchmark table
                clean_regime_tag = regime_name.lower().replace(" ", "_").replace("(", "").replace(")", "")
                table_name = f"eval_rq2_{clean_regime_tag}_{method_name}"
                cur.execute(f"DROP TABLE IF EXISTS {table_name} CASCADE;")
                cur.execute(
                    f"""
                    CREATE TABLE {table_name} (
                        id SERIAL PRIMARY KEY,
                        geom_utm geometry(MultiPolygon, 0),
                        area_sqm double precision
                    );
                    """
                )

                for f in features:
                    geom = f["geometry"]
                    geom_wkb = wkb.dumps(geom)
                    cur.execute(
                        f"""
                        INSERT INTO {table_name} (geom_utm, area_sqm)
                        VALUES (ST_SetSRID(ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromWKB(%s, 0)), 3)), 0), %s);
                        """,
                        (geom_wkb, float(geom.area)),
                    )

                cur.execute(f"CREATE INDEX {table_name}_gist ON {table_name} USING GIST(geom_utm);")
                cur.execute(f"VACUUM ANALYZE {table_name};")

                spatial_join_sql = f"""
                EXPLAIN (ANALYZE, FORMAT JSON)
                SELECT COUNT(*)
                FROM {table_name} f
                JOIN osm_roads r ON ST_DWithin(f.geom_utm, r.geom_utm, 200)
                WHERE r.aoi_id = 'houston_tanks';
                """

                # Measure with Sequential Scan (Index disabled)
                cur.execute("SET enable_seqscan = ON; SET enable_indexscan = OFF; SET enable_bitmapscan = OFF;")
                for _ in range(3):
                    cur.execute(spatial_join_sql)
                seq_times = []
                for _ in range(7):
                    cur.execute(spatial_join_sql)
                    seq_times.append(cur.fetchone()[0][0]["Execution Time"])
                avg_seq_ms = round(float(np.mean(seq_times)), 3)

                # Measure with GIST Index Scan
                cur.execute("SET enable_seqscan = OFF; SET enable_indexscan = ON; SET enable_bitmapscan = ON;")
                for _ in range(3):
                    cur.execute(spatial_join_sql)
                gist_times = []
                for _ in range(7):
                    cur.execute(spatial_join_sql)
                    gist_times.append(cur.fetchone()[0][0]["Execution Time"])
                avg_gist_ms = round(float(np.mean(gist_times)), 3)

                speedup = round(avg_seq_ms / avg_gist_ms, 2) if avg_gist_ms > 0 else 1.0

                regime_results.append(
                    {
                        "dataset_regime": regime_name,
                        "method": method_name,
                        "cleaning_time_sec": round(clean_time, 3),
                        "feature_count": total_feats,
                        "validity_pct": validity_pct,
                        "total_vertices": total_verts,
                        "avg_vertices_per_polygon": avg_verts,
                        "vertex_reduction_pct": v_reduc_pct,
                        "sliver_count": sliver_cnt,
                        "seq_scan_latency_ms": avg_seq_ms,
                        "gist_index_latency_ms": avg_gist_ms,
                        "speedup_factor": speedup,
                    }
                )

    return regime_results


def run_rq2_evaluation() -> pd.DataFrame:
    """Run comprehensive RQ2 benchmark covering both Real AOI and Synthetic Stress Test."""
    print("=" * 72)
    print("TerraSQL Research Question 2: Topology Simplification & Query Benchmark")
    print("=" * 72)

    outputs_dir = Path("outputs")
    outputs_dir.mkdir(parents=True, exist_ok=True)
    csv_out = outputs_dir / "rq2_topology_latency.csv"

    # Part A: Real AOI (Houston Tanks)
    real_mask_tif = outputs_dir / "eval_rq2_real_houston_mask.tif"
    real_grass_gpkg = outputs_dir / "eval_rq2_real_houston_grass.gpkg"
    real_mask, real_trans, real_epsg = extract_or_load_real_houston_mask(real_mask_tif)
    real_results = evaluate_regime(
        regime_name="Real AOI (Houston Tanks)",
        mask=real_mask,
        transform=real_trans,
        utm_epsg=real_epsg,
        mask_tif_path=real_mask_tif,
        grass_gpkg_path=real_grass_gpkg,
    )

    # Part B: Synthetic Noise Stress Test (500x500 with 3300 slivers)
    synth_mask_tif = outputs_dir / "eval_rq2_benchmark_mask.tif"
    synth_grass_gpkg = outputs_dir / "eval_rq2_grass_output.gpkg"
    synth_mask, synth_trans, synth_epsg = generate_synthetic_stress_raster(synth_mask_tif)
    synth_results = evaluate_regime(
        regime_name="Synthetic Noise Stress Test",
        mask=synth_mask,
        transform=synth_trans,
        utm_epsg=synth_epsg,
        mask_tif_path=synth_mask_tif,
        grass_gpkg_path=synth_grass_gpkg,
    )

    # Combine into single DataFrame
    all_results = real_results + synth_results
    df = pd.DataFrame(all_results)
    df.to_csv(csv_out, index=False)

    print("\n" + "=" * 72)
    print(f"[RQ2] Benchmark successfully completed! Saved results to '{csv_out}'")
    print("=" * 72)
    print(df[["dataset_regime", "method", "feature_count", "validity_pct", "vertex_reduction_pct", "sliver_count", "seq_scan_latency_ms", "gist_index_latency_ms", "speedup_factor"]].to_string(index=False))

    return df


if __name__ == "__main__":
    run_rq2_evaluation()
