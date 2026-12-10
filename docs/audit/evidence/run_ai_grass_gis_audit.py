from __future__ import annotations

import io
import json
import math
import shutil
import sqlite3
import sys
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
import rasterio
import torch
from rasterio.transform import from_origin
from rasterio.windows import Window
from shapely.geometry import LineString, Polygon, box, mapping
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from db.connection import get_admin_engine
from src.agent.association_miner import SpatialAssociationRuleMiner
from src.agent.query_planner import QueryPlanner
from src.config import settings
from src.imagery.spectral import compute_imagery_change_detection, compute_spectral_index
from src.ingestion.crs_utils import get_utm_epsg
from src.services.exporter import export_aoi_data
from src.services.report_generator import generate_aoi_report
from src.spatial.advanced_ops import run_advanced_spatial_operation
from src.spatial.vector_ops import run_vector_spatial_operation
from src.topology.grass_cleaner import GrassTopologyCleaner
from src.topology.postgis_ingestor import PostGISTopologyIngestor
from src.topology.python_cleaner import PythonTopologyCleaner
from src.vision.cache_utils import compute_extraction_cache_hash
from src.vision.tiled_inference import TiledInferenceEngine


def run_step4_audit() -> None:
    report: Dict[str, Any] = {"vision_audit": {}, "grass_vs_python": {}, "gis_math_audit": {}, "spatial_tools_audit": {}, "exports_reopen_audit": {}}
    eng = get_admin_engine()
    tmp_dir = Path("docs/audit/evidence/tmp_step4")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    vis_aoi = "audit_vis_tmp"
    math_aoi = "audit_math_south"

    try:
        # =====================================================================
        # PART A: REAL UNCACHED VISION INFERENCE ON REAL CROP + CACHE/UINT16
        # =====================================================================
        print("\n=== PART A: Real Uncached Vision Inference & Cache Probes ===")
        src_houston = Path("data/aois/houston_tanks.tif")
        crop_tif = tmp_dir / "houston_real_crop.tif"
        with rasterio.open(src_houston) as src:
            w = min(640, src.width)
            h = min(640, src.height)
            win = Window(0, 0, w, h)
            arr = src.read(window=win)
            tf = src.window_transform(win)
            prof = src.profile.copy()
            prof.update(width=w, height=h, transform=tf, count=3)
            with rasterio.open(crop_tif, "w", **prof) as dst:
                dst.write(arr[:3])
            wkt_utm = box(*rasterio.transform.array_bounds(h, w, tf)).wkt

        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO aois (aoi_id, name, source_type, gsd_meters, utm_epsg, raster_path, bbox_utm, bbox_4326, project_id, status)
                VALUES (:aoi, 'Audit Real Vision Crop', 'naip', 0.6, 32615, :rp,
                        ST_SetSRID(ST_GeomFromText(:wkt, 0), 0),
                        ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 32615), 32615), 4326),
                        'proj_terrasql_demo', 'ready')
                ON CONFLICT (aoi_id) DO UPDATE SET raster_path = EXCLUDED.raster_path;
            """), {"aoi": vis_aoi, "rp": str(crop_tif.resolve()), "wkt": wkt_utm})

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()

        v_engine = TiledInferenceEngine(
            gdino_model_id=settings.GDINO_MODEL_ID,
            sam_model_id=settings.SAM_MODEL_ID,
            remoteclip_variant=settings.REMOTECLIP_VARIANT,
            checkpoint_dir=settings.CHECKPOINT_DIR,
            device=settings.DEVICE,
            use_fp16=settings.USE_FP16,
        )
        t0 = time.perf_counter()
        v_res = v_engine.run_on_geotiff(crop_tif, target_label="storage tank", output_dir=tmp_dir / "vis_out", aoi_id=vis_aoi)
        v_sec = round(time.perf_counter() - t0, 3)

        alloc_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1) if torch.cuda.is_available() else 0.0
        resv_mb = round(torch.cuda.max_memory_reserved() / (1024 * 1024), 1) if torch.cuda.is_available() else 0.0

        dets = v_res.get("detections", [])
        unique_confs = len({d["score"] for d in dets})
        unique_clips = len({d["remoteclip_prob"] for d in dets})
        crops_exist = all(Path(d["crop_path"]).exists() for d in dets if d.get("crop_path"))

        # Save qualitative overlay visualization
        fig, axes = plt.subplots(1, 3, figsize=(14, 4.5), dpi=150)
        with rasterio.open(crop_tif) as s:
            rgb_viz = np.transpose(s.read([1, 2, 3]), (1, 2, 0))
        with rasterio.open(v_res["mask_path"]) as m_src:
            mask_viz = m_src.read(1)
        axes[0].imshow(rgb_viz)
        axes[0].set_title(f"Houston Crop RGB ({len(dets)} raw GDINO+CLIP dets)")
        for d in dets:
            bx1, by1, bx2, by2 = d["box"]
            rect = plt.Rectangle((bx1, by1), bx2 - bx1, by2 - by1, fill=False, edgecolor="#facc15", linewidth=1.2)
            axes[0].add_patch(rect)
        axes[0].axis("off")

        axes[1].imshow(mask_viz, cmap="viridis")
        axes[1].set_title("SAM Mask Stitch")
        axes[1].axis("off")

        # Test GRASS vs Python on the REAL mask!
        py_recs = PythonTopologyCleaner.clean_mask(mask_viz, tf, mode="python_morph", min_area_sqm=15.0, simplify_tol=1.0)
        grass_cleaner = GrassTopologyCleaner()
        grass_gpkg = tmp_dir / "grass_real_crop.gpkg"
        t_gr = time.perf_counter()
        gr_recs = grass_cleaner.clean_mask_geotiff(v_res["mask_path"], grass_gpkg, utm_epsg=32615, min_area=15.0, simplify_tol=1.0)
        gr_sec = round(time.perf_counter() - t_gr, 3)

        axes[2].imshow(rgb_viz)
        for r in py_recs:
            xs, ys = r["geometry"].exterior.xy
            pxs, pys = (~tf) * (np.array(xs), np.array(ys))
            axes[2].plot(pxs, pys, color="#10b981", linewidth=1.5)
        axes[2].set_title(f"Post-Topology Vector Polygons (Py={len(py_recs)}, GRASS={len(gr_recs)})")
        axes[2].axis("off")
        fig.tight_layout()
        qual_png = Path("docs/audit/evidence/audit_uncached_detection_overlay.png")
        fig.savefig(qual_png, dpi=150)
        plt.close(fig)

        # Ingest real crop detections into audit AOI & inspect DB per-object scores
        ingestor = PostGISTopologyIngestor(engine=eng)
        ing_a = ingestor.ingest_features(
            aoi_id=vis_aoi, class_label="storage tank", extraction_mode="terrasql_hybrid",
            cleaning_mode="python_morph", cleaned_records=py_recs, utm_epsg=32615,
            detections_meta=dets, box_threshold=0.12, min_score=0.22,
        )

        # Verify zero-detection caching
        zero_res = v_engine.run_on_geotiff(crop_tif, target_label="windmill turbine tower", output_dir=tmp_dir / "vis_zero", box_threshold=0.35, min_final_score=0.45, aoi_id=vis_aoi)
        ing_zero = ingestor.ingest_features(
            aoi_id=vis_aoi, class_label="windmill turbine tower", extraction_mode="terrasql_hybrid",
            cleaning_mode="python_morph", cleaned_records=[], utm_epsg=32615,
            box_threshold=0.35, min_score=0.45,
        )
        planner = QueryPlanner(engine=eng)
        req_zero, zeros_list, hit_zero = planner._check_vlm_needed(
            aoi_id=vis_aoi, unmapped_targets=["windmill turbine tower"],
            cleaning_mode="python_morph", box_threshold=0.35, min_score=0.45,
        )

        # Verify Cache-Coherency Bug (Config A -> Config B -> re-check Config A)
        ing_b = ingestor.ingest_features(
            aoi_id=vis_aoi, class_label="storage tank", extraction_mode="terrasql_hybrid",
            cleaning_mode="python_morph", cleaned_records=py_recs[:1], utm_epsg=32615,
            box_threshold=0.45, min_score=0.50,
        )
        req_a_again, _, hit_a_again = planner._check_vlm_needed(
            aoi_id=vis_aoi, unmapped_targets=["storage tank"],
            cleaning_mode="python_morph", box_threshold=0.12, min_score=0.22,
        )

        # Verify Sentinel-2 uint16 crash reproduction
        u16_tif = tmp_dir / "sentinel_u16_test.tif"
        u16_arr = np.full((3, 64, 64), 1200, dtype=np.uint16)
        with rasterio.open(u16_tif, "w", driver="GTiff", width=64, height=64, count=3, dtype="uint16", crs="EPSG:32615", transform=from_origin(295000, 3290000, 10, 10)) as dst:
            dst.write(u16_arr)
        uint16_error = None
        try:
            v_engine.run_on_geotiff(u16_tif, target_label="storage tank", output_dir=tmp_dir / "vis_u16")
        except Exception as exc:
            uint16_error = f"{type(exc).__name__}: {exc}"

        report["vision_audit"] = {
            "detections_count": len(dets),
            "unique_scores": unique_confs,
            "unique_remoteclip_probs": unique_clips,
            "all_crops_saved": crops_exist,
            "inference_sec": v_sec,
            "peak_vram_allocated_mb": alloc_mb,
            "peak_vram_reserved_mb": resv_mb,
            "py_cleaned_count": len(py_recs),
            "db_inserted_count": ing_a["inserted_count"],
            "zero_det_cached_correctly": (not req_zero and "windmill turbine tower" in zeros_list and hit_zero),
            "cache_coherency_false_hit_on_A_after_B": hit_a_again,
            "uint16_sentinel2_error": uint16_error,
            "qualitative_grid": str(qual_png),
        }

        # =====================================================================
        # PART B: GRASS GIS 8.5 REAL SUBPROCESS VS PYTHON CLEANER + FALLBACK
        # =====================================================================
        print("\n=== PART B: GRASS GIS 8.5 Real Subprocess Comparison ===")
        raw_recs = PythonTopologyCleaner.clean_mask(mask_viz, tf, mode="raw", min_area_sqm=0.0, simplify_tol=0.0)
        py_area = round(sum(r["area_sqm"] for r in py_recs), 2)
        gr_area = round(sum(r["area_sqm"] for r in gr_recs), 2)
        raw_area = round(sum(r["area_sqm"] for r in raw_recs), 2)

        fb_cleaner = GrassTopologyCleaner(grass_bin="nonexistent_grass_999")
        fb_recs = fb_cleaner.clean_mask_geotiff(v_res["mask_path"], tmp_dir / "grass_fb.gpkg", utm_epsg=32615)

        report["grass_vs_python"] = {
            "grass_binary": grass_cleaner.grass_bin,
            "grass_available": grass_cleaner.is_available(),
            "grass_engine_used": grass_cleaner.last_engine_used,
            "raw": {"count": len(raw_recs), "vertices": sum(r["vertex_count"] for r in raw_recs), "area_sqm": raw_area},
            "python_morph": {"count": len(py_recs), "vertices": sum(r["vertex_count"] for r in py_recs), "valid_all": all(r["is_valid"] for r in py_recs), "area_sqm": py_area},
            "grass_gis_8": {"count": len(gr_recs), "vertices": sum(r["vertex_count"] for r in gr_recs), "valid_all": all(r["is_valid"] for r in gr_recs), "area_sqm": gr_area, "sec": gr_sec},
            "fallback_test": {"engine_used": fb_cleaner.last_engine_used, "reason": fb_cleaner.last_fallback_reason, "count": len(fb_recs)},
        }

        # =====================================================================
        # PART C: CONTROLLED SOUTHERN HEMISPHERE GIS MATH & ALL SPATIAL TOOLS
        # =====================================================================
        print("\n=== PART C: Southern Hemisphere GIS Correctness & Spatial Tools ===")
        assert get_utm_epsg(-95.10, 29.72) == 32615
        syd_epsg = get_utm_epsg(151.2093, -33.8688)  # Sydney Australia -> EPSG:32756

        # Known exact 100m x 50m box = 5000 sqm, perimeter 300m, and disjoint box 100m away
        # Origin in UTM 32756 near Sydney: Easting 334000, Northing 6250000
        ox, oy = 334000.0, 6250000.0
        poly_a = Polygon([(ox, oy), (ox + 100, oy), (ox + 100, oy + 50), (ox, oy + 50)])
        poly_b = Polygon([(ox + 200, oy), (ox + 250, oy), (ox + 250, oy + 50), (ox + 200, oy + 50)])
        poly_touch = Polygon([(ox + 100, oy), (ox + 140, oy), (ox + 140, oy + 50), (ox + 100, oy + 50)])
        road_1 = LineString([(ox, oy - 20.0), (ox + 150.0, oy - 20.0)])
        road_2 = LineString([(ox + 150.0, oy - 20.0), (ox + 250.0, oy - 20.0)])
        water_1 = LineString([(ox - 30.0, oy), (ox - 30.0, oy + 50.0)])
        aoi_bounds_utm = box(ox - 100, oy - 100, ox + 400, oy + 200)

        # Synthetic 32x32 10m resolution DEM sloping gently upward in Easting (slope dz/dx = 0.1 -> ~5.71 deg)
        dem_path = tmp_dir / "syd_dem.tif"
        dem_arr = np.zeros((32, 32), dtype=np.float32)
        for col in range(32):
            dem_arr[:, col] = 10.0 + col * 1.0  # 1m rise per 10m pixel -> gradient 0.1 -> atan(0.1) = 5.7106 deg
        dem_tf = from_origin(ox - 60.0, oy + 220.0, 10.0, 10.0)
        with rasterio.open(dem_path, "w", driver="GTiff", width=32, height=32, count=1, dtype="float32", crs=f"EPSG:{syd_epsg}", transform=dem_tf, nodata=-9999.0) as dst:
            dst.write(dem_arr, 1)

        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO aois (aoi_id, name, source_type, gsd_meters, utm_epsg, raster_path, bbox_utm, bbox_4326, project_id, status)
                VALUES (:aoi, 'Audit Southern Math AOI', 'dem_synthetic', 10.0, :epsg, :rp,
                        ST_SetSRID(ST_GeomFromText(:wkt, 0), 0),
                        ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, :epsg), :epsg), 4326),
                        'proj_terrasql_demo', 'ready')
                ON CONFLICT (aoi_id) DO UPDATE SET utm_epsg = EXCLUDED.utm_epsg, raster_path = EXCLUDED.raster_path;
            """), {"aoi": math_aoi, "epsg": syd_epsg, "rp": str(dem_path.resolve()), "wkt": aoi_bounds_utm.wkt})

            conn.execute(text("DELETE FROM imagery_assets WHERE aoi_id = :aoi;"), {"aoi": math_aoi})
            conn.execute(text("""
                INSERT INTO imagery_assets (id, aoi_id, project_id, provider, collection_name, item_id, gsd_meters, crs_epsg, band_names, file_path, is_active, metadata_json)
                VALUES (:id, :aoi, 'proj_terrasql_demo', 'audit', 'synthetic_dem_srtm', 'dem_test', 10.0, :epsg, CAST(:bn AS jsonb), :fp, TRUE, '{"is_dem":"true"}');
            """), {"id": f"img_{math_aoi}_dem", "aoi": math_aoi, "epsg": syd_epsg, "bn": json.dumps(["Elevation"]), "fp": str(dem_path.resolve())})

            conn.execute(text("DELETE FROM vlm_extracted_features WHERE aoi_id = :aoi;"), {"aoi": math_aoi})
            for lbl, conf, poly in [("tank", 0.90, poly_a), ("tank", 0.80, poly_b)]:
                conn.execute(text("""
                    INSERT INTO vlm_extracted_features (aoi_id, class_label, extraction_mode, cleaning_mode, confidence, area_sqm, vertex_count, is_valid_geom, geom_utm, geom_4326)
                    VALUES (:aoi, :lbl, 'audit', 'python_morph', :conf, :area, 5, TRUE,
                            ST_Multi(ST_SetSRID(ST_GeomFromText(:wkt, 0), 0)),
                            ST_Multi(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, :epsg), :epsg), 4326)));
                """), {"aoi": math_aoi, "lbl": lbl, "conf": conf, "area": float(poly.area), "wkt": poly.wkt, "epsg": syd_epsg})

            conn.execute(text("DELETE FROM osm_buildings WHERE aoi_id = :aoi;"), {"aoi": math_aoi})
            conn.execute(text("""
                INSERT INTO osm_buildings (aoi_id, osm_id, name, building_type, area_sqm, geom_utm, geom_4326)
                VALUES (:aoi, 'b1', 'Adjacent Shed', 'industrial', :area,
                        ST_SetSRID(ST_GeomFromText(:wkt, 0), 0),
                        ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, :epsg), :epsg), 4326));
            """), {"aoi": math_aoi, "area": float(poly_touch.area), "wkt": poly_touch.wkt, "epsg": syd_epsg})

            conn.execute(text("DELETE FROM osm_roads WHERE aoi_id = :aoi;"), {"aoi": math_aoi})
            for rid, rline in [("r1", road_1), ("r2", road_2)]:
                conn.execute(text("""
                    INSERT INTO osm_roads (aoi_id, osm_id, name, highway_type, geom_utm, geom_4326)
                    VALUES (:aoi, :oid, 'Audit Access Rd', 'service',
                            ST_SetSRID(ST_GeomFromText(:wkt, 0), 0),
                            ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, :epsg), :epsg), 4326));
                """), {"aoi": math_aoi, "oid": rid, "wkt": rline.wkt, "epsg": syd_epsg})

            conn.execute(text("DELETE FROM osm_waterways WHERE aoi_id = :aoi;"), {"aoi": math_aoi})
            conn.execute(text("""
                INSERT INTO osm_waterways (aoi_id, osm_id, name, waterway_type, geom_utm, geom_4326)
                VALUES (:aoi, 'w1', 'Audit Canal', 'canal',
                        ST_SetSRID(ST_GeomFromText(:wkt, 0), 0),
                        ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, :epsg), :epsg), 4326));
            """), {"aoi": math_aoi, "wkt": water_1.wkt, "epsg": syd_epsg})

        # Verify Association Rule Miner across radii (50m -> only poly_a = 1/2 = 50%; 500m -> both 2/2 = 100%)
        miner = SpatialAssociationRuleMiner(engine=eng)
        rules_50 = miner.mine_rules(math_aoi, "tank", ["osm_waterways"], distance_meters=50.0)
        rules_500 = miner.mine_rules(math_aoi, "tank", ["osm_waterways"], distance_meters=500.0)

        # Execute ALL vector ops cleanly
        vec_checks: Dict[str, Any] = {}
        for op in ["buffer", "area", "perimeter", "centroid", "bbox", "filter", "dissolve", "clustering"]:
            out = run_vector_spatial_operation(math_aoi, op, "vlm_extracted_features", params={"eps_meters": 300.0, "min_points": 2})
            vec_checks[op] = {"row_count": out["row_count"], "first_row": out["rows"][0] if out["rows"] else None}

        for op in ["union", "difference", "spatial_join", "nearest_neighbor", "distance", "touches", "within", "contains", "overlaps", "intersection", "clip"]:
            out = run_vector_spatial_operation(math_aoi, op, "vlm_extracted_features", "osm_buildings", params={"distance_meters": 50.0})
            vec_checks[op] = {"row_count": out["row_count"], "first_row": out["rows"][0] if out["rows"] else None}

        # Advanced ops (Terrain + Routing + Zonal + Suitability)
        adv_checks: Dict[str, Any] = {}
        slope_res = run_advanced_spatial_operation(math_aoi, "terrain_slope")
        aspect_res = run_advanced_spatial_operation(math_aoi, "terrain_aspect")

        from pyproj import Transformer
        tf4326 = Transformer.from_crs(f"EPSG:{syd_epsg}", "EPSG:4326", always_xy=True)
        o_lon, o_lat = tf4326.transform(ox + 10.0, oy + 25.0)
        t_lon, t_lat = tf4326.transform(ox + 150.0, oy + 25.0)
        los_res = run_advanced_spatial_operation(math_aoi, "line_of_sight", {"observer_lon": o_lon, "observer_lat": o_lat, "target_lon": t_lon, "target_lat": t_lat})
        view_res = run_advanced_spatial_operation(math_aoi, "viewshed", {"observer_lon": o_lon, "observer_lat": o_lat, "radius_meters": 150.0})
        s_lon, s_lat = tf4326.transform(ox, oy - 20.0)
        e_lon, e_lat = tf4326.transform(ox + 250.0, oy - 20.0)
        route_res = run_advanced_spatial_operation(math_aoi, "shortest_path", {"start_lon": s_lon, "start_lat": s_lat, "end_lon": e_lon, "end_lat": e_lat})
        svc_res = run_advanced_spatial_operation(math_aoi, "service_area", {"start_lon": s_lon, "start_lat": s_lat, "max_distance_meters": 300.0})
        zonal_res = run_advanced_spatial_operation(math_aoi, "zonal_statistics")
        suit_res = run_advanced_spatial_operation(math_aoi, "multi_criteria_suitability", {"grid_cell_meters": 100.0})

        expected_slope_deg = round(math.degrees(math.atan(0.1)), 2)
        adv_checks = {
            "expected_slope_deg": expected_slope_deg,
            "slope": slope_res["rows"][0],
            "aspect": aspect_res["rows"][0],
            "los": los_res["rows"][0],
            "viewshed": view_res["rows"][0],
            "shortest_path": route_res["rows"][0],
            "service_area": svc_res["rows"][0],
            "zonal_stats_rows": zonal_res["row_count"],
            "zonal_stats_sample": zonal_res["rows"][0] if zonal_res["rows"] else None,
            "suitability_rows": suit_res["row_count"],
        }

        report["gis_math_audit"] = {
            "southern_utm_epsg": syd_epsg,
            "area_expected_5000_2500": [r["area_sqm"] for r in vec_checks["area"]["first_row"] and run_vector_spatial_operation(math_aoi, "area", "vlm_extracted_features")["rows"]],
            "rules_50m": [r.model_dump() for r in rules_50],
            "rules_500m": [r.model_dump() for r in rules_500],
        }
        report["spatial_tools_audit"] = {"vector": vec_checks, "advanced": adv_checks}

        # =====================================================================
        # PART D: REOPEN & INSPECT ALL EXPORT FORMATS (ON CONTROLLED MATH AOI + HOUSTON)
        # =====================================================================
        print("\n=== PART D: Reopen & Inspect All Export Formats ===")
        exp_audit: Dict[str, Any] = {}
        # GeoJSON reopen
        gj_p, _, _ = export_aoi_data(math_aoi, "geojson", "vlm_extracted_features")
        gj_gdf = gpd.read_file(gj_p)
        exp_audit["geojson"] = {"count": len(gj_gdf), "crs": str(gj_gdf.crs), "all_valid": bool(gj_gdf.geometry.is_valid.all())}
        gj_p.parent.mkdir(parents=True, exist_ok=True); shutil.rmtree(gj_p.parent, ignore_errors=True)

        # GPKG reopen
        gk_p, _, _ = export_aoi_data(math_aoi, "gpkg", "all")
        with sqlite3.connect(gk_p) as sc:
            gpkg_tables = [r[0] for r in sc.execute("SELECT table_name FROM gpkg_contents;").fetchall()]
        exp_audit["gpkg"] = {"layers": gpkg_tables, "vlm_count": len(gpd.read_file(gk_p, layer="vlm_extracted_features"))}
        shutil.rmtree(gk_p.parent, ignore_errors=True)

        # Shapefile ZIP reopen
        sp_p, _, _ = export_aoi_data(math_aoi, "shapefile", "vlm_extracted_features")
        shp_gdf = gpd.read_file(f"zip://{sp_p}")
        exp_audit["shapefile"] = {"count": len(shp_gdf), "crs": str(shp_gdf.crs), "columns": list(shp_gdf.columns)}
        shutil.rmtree(sp_p.parent, ignore_errors=True)

        # Excel XLSX reopen
        xl_p, _, _ = export_aoi_data(math_aoi, "xlsx", "vlm_extracted_features")
        wb = openpyxl.load_workbook(xl_p)
        ws = wb.active
        exp_audit["xlsx"] = {"sheet": ws.title, "rows_including_header": ws.max_row, "cols": ws.max_column, "header": [c.value for c in ws[1]]}
        wb.close()
        shutil.rmtree(xl_p.parent, ignore_errors=True)

        # GeoTIFF reopen (Houston primary)
        tf_p, _, _ = export_aoi_data("houston_tanks", "geotiff")
        with rasterio.open(tf_p) as rdst:
            exp_audit["geotiff"] = {"width": rdst.width, "height": rdst.height, "count": rdst.count, "crs": str(rdst.crs)}
        shutil.rmtree(tf_p.parent, ignore_errors=True)

        # PDF & HTML report reopen (test unescaped `&` in project title too!)
        rep_html_p, _, _ = generate_aoi_report(math_aoi, fmt="html", project_title="Audit Report")
        html_txt = rep_html_p.read_text(encoding="utf-8")
        rep_pdf_p, _, _ = generate_aoi_report(math_aoi, fmt="pdf", project_title="Audit Report Safe")
        pdf_hdr = rep_pdf_p.read_bytes()[:8]
        xml_crash_msg = None
        try:
            rep_bad, _, _ = generate_aoi_report(math_aoi, fmt="pdf", project_title="Oil & Gas <Test>")
            rep_bad.unlink(missing_ok=True)
        except Exception as exc:
            xml_crash_msg = f"{type(exc).__name__}: {exc}"
        rep_html_p.unlink(missing_ok=True)
        rep_pdf_p.unlink(missing_ok=True)
        exp_audit["reports"] = {"html_contains_aoi": math_aoi in html_txt, "pdf_header": pdf_hdr.decode("ascii", errors="ignore"), "pdf_unescaped_xml_crash": xml_crash_msg}

        report["exports_reopen_audit"] = exp_audit

    finally:
        # Clean up isolated audit AOIs cleanly from DB & disk
        with eng.begin() as conn:
            for aoi in (vis_aoi, math_aoi):
                conn.execute(text("DELETE FROM vlm_extracted_features WHERE aoi_id = :a;"), {"a": aoi})
                conn.execute(text("DELETE FROM extraction_cache_log WHERE aoi_id = :a;"), {"a": aoi})
                conn.execute(text("DELETE FROM osm_buildings WHERE aoi_id = :a;"), {"a": aoi})
                conn.execute(text("DELETE FROM osm_roads WHERE aoi_id = :a;"), {"a": aoi})
                conn.execute(text("DELETE FROM osm_waterways WHERE aoi_id = :a;"), {"a": aoi})
                conn.execute(text("DELETE FROM imagery_assets WHERE aoi_id = :a;"), {"a": aoi})
                conn.execute(text("DELETE FROM jobs WHERE aoi_id = :a;"), {"a": aoi})
                conn.execute(text("DELETE FROM aois WHERE aoi_id = :a;"), {"a": aoi})
        shutil.rmtree(Path(settings.CROPS_DIR) / vis_aoi, ignore_errors=True)
        shutil.rmtree(tmp_dir, ignore_errors=True)

    out_json = Path("docs/audit/evidence/step4_ai_grass_gis_audit.json")
    out_json.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print("Saved Step 4 evidence to:", out_json)


if __name__ == "__main__":
    run_step4_audit()
