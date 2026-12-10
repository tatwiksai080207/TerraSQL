from __future__ import annotations
import sys
from pathlib import Path
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from sqlalchemy import text

# Ensure project root is in python path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.connection import get_admin_engine
from src.topology.python_cleaner import PythonTopologyCleaner
from src.topology.grass_cleaner import GrassTopologyCleaner
from src.topology.postgis_ingestor import PostGISTopologyIngestor


def create_synthetic_test_mask() -> tuple[np.ndarray, rasterio.Affine]:
    """Generate synthetic 500x500 mask containing speckles, slivers, jagged staircases, and bowties.
    
    Resolution: 0.6 m GSD (1 pixel = 0.36 m^2).
    """
    mask = np.zeros((500, 500), dtype=np.uint8)

    # 1. 1-pixel isolated speckles (0.36 m^2 each)
    mask[10, 10] = 255
    mask[25, 45] = 255
    mask[70, 130] = 255

    # 2. Small sliver (3x3 = 9 pixels = 3.24 m^2 < 15 m^2)
    mask[30:33, 30:33] = 255

    # 3. Jagged staircase polygon with high vertex density
    for i in range(50):
        mask[100 + i, 100 + (i // 2) * 2 : 100 + (i // 2) * 2 + 30] = 255

    # 4. Hourglass / bowtie shape touching at a single vertex point
    for i in range(15):
        mask[250 + i, 250 - i : 250 + i + 1] = 255
    for i in range(15):
        mask[265 + i, 250 - (14 - i) : 250 + (14 - i) + 1] = 255

    # 5. Large clean storage tank-like feature (40x40 = 1600 pixels = 576 m^2)
    mask[350:390, 350:390] = 255

    transform = from_origin(285000, 3290000, 0.6, 0.6)
    return mask, transform


def test_synthetic_mask_python_morph():
    """Verify python_morph achieves 100% validity, removes slivers < 15 m^2, and cuts vertices by > 40%."""
    mask, transform = create_synthetic_test_mask()

    # Mode 1: raw polygonization baseline
    raw_records = PythonTopologyCleaner.clean_mask(mask, transform, mode="raw")
    raw_vertex_count = sum(r["vertex_count"] for r in raw_records)
    raw_sliver_count = sum(1 for r in raw_records if r["area_sqm"] < 15.0)

    print(f"\n[Raw] Features: {len(raw_records)} | Vertices: {raw_vertex_count} | Slivers (<15 m^2): {raw_sliver_count}")
    assert raw_sliver_count > 0, "Synthetic mask should contain slivers in raw mode."

    # Mode 2: python_morph topology cleaning
    morph_records = PythonTopologyCleaner.clean_mask(
        mask, transform, mode="python_morph", min_area_sqm=15.0, simplify_tol=1.0
    )
    morph_vertex_count = sum(r["vertex_count"] for r in morph_records)
    morph_sliver_count = sum(1 for r in morph_records if r["area_sqm"] < 15.0)

    vertex_reduction_pct = ((raw_vertex_count - morph_vertex_count) / raw_vertex_count) * 100.0
    print(f"[PythonMorph] Features: {len(morph_records)} | Vertices: {morph_vertex_count} | Reduction: {vertex_reduction_pct:.1f}%")

    # Mandatory criteria checks
    assert all(r["is_valid"] for r in morph_records), "All morph geometries must have 100% validity."
    assert morph_sliver_count == 0, f"Slivers were not eliminated: {morph_sliver_count} remaining."
    assert vertex_reduction_pct > 40.0, f"Vertex reduction was only {vertex_reduction_pct:.1f}%, expected > 40%."


def test_grass_cleaner_and_fallback(tmp_path: Path):
    """Verify Headless GRASS GIS 8 topology cleaning and graceful fallback to python_morph."""
    mask, transform = create_synthetic_test_mask()
    mask_tif = tmp_path / "synthetic_mask.tif"
    out_gpkg = tmp_path / "synthetic_grass.gpkg"

    with rasterio.open(
        mask_tif, "w",
        driver="GTiff",
        height=mask.shape[0], width=mask.shape[1], count=1,
        dtype=rasterio.uint8,
        crs="EPSG:32615",
        transform=transform,
    ) as dst:
        dst.write(mask, 1)

    cleaner = GrassTopologyCleaner()
    if cleaner.is_available():
        print(f"\nTesting headless GRASS GIS at {cleaner.grass_bin}...")
        records = cleaner.clean_mask_geotiff(
            mask_tif, out_gpkg, utm_epsg=32615, min_area=15.0, simplify_tol=1.0
        )
        assert out_gpkg.exists(), f"GeoPackage output missing at {out_gpkg}"
        assert len(records) > 0, "GRASS should return valid cleaned polygons."
        assert all(r["is_valid"] for r in records), "GRASS features must be 100% topologically valid."
        assert all(r["area_sqm"] >= 15.0 for r in records), "GRASS features must remove slivers < 15 m^2."
        print(f"GRASS successfully cleaned {len(records)} polygons with 100% validity.")

    # Test graceful fallback when GRASS binary is not available
    fallback_gpkg = tmp_path / "fallback_cleaned.gpkg"
    mock_cleaner = GrassTopologyCleaner(grass_bin="nonexistent_grass_bin_xyz")
    assert not mock_cleaner.is_available()

    fallback_records = mock_cleaner.clean_mask_geotiff(
        mask_tif, fallback_gpkg, utm_epsg=32615, min_area=15.0, simplify_tol=1.0
    )
    assert fallback_gpkg.exists(), "Fallback must generate a valid GeoPackage."
    assert len(fallback_records) > 0, "Fallback must return cleaned features."
    assert all(r["is_valid"] for r in fallback_records), "Fallback features must be 100% valid."


def test_houston_tanks_end_to_end_ingestion(tmp_path: Path):
    """Verify ingestion into PostGIS and check cache log using an isolated synthetic test label with cleanup."""
    engine = get_admin_engine()
    ingestor = PostGISTopologyIngestor(engine=engine)
    test_label = "__pytest_synthetic_tank__"

    # Synthetic squares purely for testing geometry repair, cache logging, and GIST indexing
    tanks_mask = np.zeros((600, 600), dtype=np.uint8)
    tanks_mask[100:150, 100:150] = 255
    tanks_mask[200:250, 200:250] = 255
    tanks_mask[300:350, 300:350] = 255

    transform = from_origin(286000.0, 3291000.0, 0.6, 0.6)
    cleaned_records = PythonTopologyCleaner.clean_mask(
        tanks_mask, transform, mode="python_morph", min_area_sqm=15.0, simplify_tol=1.0
    )

    assert len(cleaned_records) == 3

    try:
        # Ingest synthetic test records under isolated test_label
        res = ingestor.ingest_features(
            aoi_id="houston_tanks",
            class_label=test_label,
            extraction_mode="terrasql_hybrid",
            cleaning_mode="python_morph",
            cleaned_records=cleaned_records,
            utm_epsg=32615,
            confidence=0.89,
            remoteclip_prob=0.85,
            gdino_score=0.92,
            inference_sec=2.45,
            cleaning_sec=0.18,
            invalid_raw_cnt=0,
        )

        assert res["inserted_count"] == 3

        # Verify database state
        with engine.connect() as conn:
            # 1. Verify vlm_extracted_features
            rows = conn.execute(
                text("""
                    SELECT id, aoi_id, class_label, cleaning_mode, area_sqm, vertex_count, is_valid_geom,
                           ST_GeometryType(geom_utm) AS type_utm,
                           ST_GeometryType(geom_4326) AS type_4326,
                           ST_SRID(geom_utm) AS srid_utm,
                           ST_SRID(geom_4326) AS srid_4326
                    FROM vlm_extracted_features
                    WHERE aoi_id = 'houston_tanks' AND class_label = :lbl AND cleaning_mode = 'python_morph';
                """),
                {"lbl": test_label},
            ).fetchall()

            assert len(rows) == 3
            for row in rows:
                assert row.aoi_id == "houston_tanks"
                assert row.class_label == test_label
                assert row.is_valid_geom is True
                assert row.type_utm == "ST_MultiPolygon"
                assert row.type_4326 == "ST_MultiPolygon"
                assert row.srid_utm == 0
                assert row.srid_4326 == 4326

            # 2. Verify extraction_cache_log
            log_entry = conn.execute(
                text("""
                    SELECT feature_count, inference_sec, cleaning_sec, invalid_raw_cnt, invalid_cln_cnt
                    FROM extraction_cache_log
                    WHERE aoi_id = 'houston_tanks' AND class_label = :lbl AND cleaning_mode = 'python_morph';
                """),
                {"lbl": test_label},
            ).fetchone()

            assert log_entry is not None
            assert log_entry.feature_count == 3
            assert log_entry.inference_sec == 2.45

            # 3. Verify GIST index spatial query health
            spatial_hit_cnt = conn.execute(
                text("""
                    SELECT count(*)
                    FROM vlm_extracted_features
                    WHERE aoi_id = 'houston_tanks'
                      AND class_label = :lbl
                      AND ST_DWithin(geom_utm, ST_SetSRID(ST_Point(286060.0, 3290925.0), 0), 100.0);
                """),
                {"lbl": test_label},
            ).scalar()

            assert spatial_hit_cnt >= 1, f"Expected at least 1 spatial index hit near Tank 1, got {spatial_hit_cnt}"
            print(f"PostGIS verification passed: 3 synthetic test features verified and isolated ({spatial_hit_cnt} spatial hit).")
    finally:
        # Clean up isolated synthetic test rows so pytest never pollutes real AOI data
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM vlm_extracted_features WHERE class_label = :lbl"),
                {"lbl": test_label},
            )
            conn.execute(
                text("DELETE FROM extraction_cache_log WHERE class_label = :lbl"),
                {"lbl": test_label},
            )
