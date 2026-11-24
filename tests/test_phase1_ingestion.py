"""
Automated pytest suite for Phase 1: Real Sub-Meter GeoTIFF & OSMnx 2.x Ingestion Pipeline.
"""
from __future__ import annotations
import sys
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).parent.parent.resolve()))

import pytest
import numpy as np
import rasterio
from sqlalchemy import text
from src.config import settings
from db.connection import get_admin_engine
from src.ingestion.crs_utils import get_utm_epsg


def test_utm_zone_calculation():
    """Verify UTM zone calculation across both eastern and western hemispheres."""
    # Bengaluru Peenya (Eastern Hemisphere, North)
    bengaluru_epsg = get_utm_epsg(77.515, 13.030)
    assert bengaluru_epsg == 32643, f"Expected EPSG:32643 for Bengaluru, got {bengaluru_epsg}"

    # Houston Tanks (Western Hemisphere, North)
    houston_epsg = get_utm_epsg(-95.205, 29.727)
    assert houston_epsg == 32615, f"Expected EPSG:32615 for Houston, got {houston_epsg}"

    # Southern hemisphere test case
    sydney_epsg = get_utm_epsg(151.2093, -33.8688)
    assert sydney_epsg == 32756, f"Expected EPSG:32756 for Sydney, got {sydney_epsg}"


def test_demo_aois_in_database():
    """Verify both demo AOIs are registered in PostGIS with valid geometries."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        res = conn.execute(
            text("SELECT aoi_id, name, utm_epsg, gsd_meters, ST_IsValid(bbox_4326), ST_IsValid(bbox_utm) FROM aois ORDER BY aoi_id;")
        )
        rows = {row[0]: row for row in res.fetchall()}

        assert "bengaluru_peenya" in rows, "bengaluru_peenya missing from aois table"
        assert "houston_tanks" in rows, "houston_tanks missing from aois table"

        # Check Bengaluru
        b_row = rows["bengaluru_peenya"]
        assert b_row[2] == 32643
        assert b_row[3] > 0.0 and b_row[3] < 1.0  # Sub-meter GSD
        assert b_row[4] is True  # Valid 4326 geometry
        assert b_row[5] is True  # Valid UTM geometry

        # Check Houston
        h_row = rows["houston_tanks"]
        assert h_row[2] == 32615
        assert h_row[3] > 0.0 and h_row[3] < 1.0  # Sub-meter GSD
        assert h_row[4] is True
        assert h_row[5] is True


def test_geotiff_rasters_valid():
    """Verify both GeoTIFF rasters exist on disk, are projected in meters, and contain valid RGB data."""
    aois_dir = settings.DATA_DIR / "aois"
    expected_tifs = {
        "bengaluru_peenya": (32643, aois_dir / "bengaluru_peenya.tif"),
        "houston_tanks": (32615, aois_dir / "houston_tanks.tif"),
    }

    for aoi_id, (expected_epsg, tif_path) in expected_tifs.items():
        assert tif_path.exists(), f"GeoTIFF for {aoi_id} not found at {tif_path}"
        assert tif_path.stat().st_size > 10000, f"GeoTIFF file is too small: {tif_path}"

        with rasterio.open(tif_path) as src:
            assert src.crs is not None, f"CRS missing for {tif_path}"
            assert src.crs.is_projected is True, f"GeoTIFF must have a projected metric CRS: {src.crs}"
            assert src.crs.to_epsg() == expected_epsg, f"Expected EPSG:{expected_epsg}, got {src.crs.to_epsg()}"
            assert src.count == 3, f"Expected 3-band RGB image, got {src.count} bands"

            # Check sub-meter resolution
            res_x, res_y = abs(src.res[0]), abs(src.res[1])
            assert res_x < 1.0 and res_y < 1.0, f"Expected sub-meter GSD, got ({res_x:.3f}, {res_y:.3f})"

            # Read a small window and verify non-zero pixel data
            sample = src.read(window=rasterio.windows.Window(0, 0, min(100, src.width), min(100, src.height)))
            assert sample.max() > 0, f"Image raster {tif_path} contains all zero pixels"


def test_osm_layers_populated():
    """Verify OSM vector layers (waterways, roads, buildings) exist in PostGIS for both AOIs."""
    engine = get_admin_engine()
    with engine.connect() as conn:
        for aoi_id in ["bengaluru_peenya", "houston_tanks"]:
            # Check roads
            r_cnt = conn.execute(
                text("SELECT count(*) FROM osm_roads WHERE aoi_id = :aoi AND ST_IsValid(geom_utm);"),
                {"aoi": aoi_id},
            ).scalar()
            assert r_cnt > 0, f"No valid OSM roads found for AOI {aoi_id}"

            # Check buildings
            b_cnt = conn.execute(
                text("SELECT count(*) FROM osm_buildings WHERE aoi_id = :aoi AND ST_IsValid(geom_utm);"),
                {"aoi": aoi_id},
            ).scalar()
            assert b_cnt > 0, f"No valid OSM buildings found for AOI {aoi_id}"

            # Check waterways
            w_cnt = conn.execute(
                text("SELECT count(*) FROM osm_waterways WHERE aoi_id = :aoi;"),
                {"aoi": aoi_id},
            ).scalar()
            # Waterways count can be 0 or more depending on proximity to water bodies in Peenya/Houston
            assert w_cnt is not None
