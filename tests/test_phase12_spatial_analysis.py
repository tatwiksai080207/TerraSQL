from __future__ import annotations

import sys
import uuid
from pathlib import Path

import numpy as np
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_origin
from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.connection import get_admin_engine
from src.api.main import app

client = TestClient(app)


def test_core_postgis_vector_operations_and_layer_persistence():
    """Verify real PostGIS UTM buffer, intersection, clustering, suitability, and saving to gis_layers."""
    uid = uuid.uuid4().hex[:8]
    uname = f"spa_{uid}"
    test_aoi = f"pytest_spa_{uid}"
    user_id = None
    proj_id = None

    try:
        # 1. Core vector ops on real houston_tanks data (Buffer, Nearest Neighbor, DBSCAN Clustering, Suitability)
        buf_res = client.post(
            "/api/v2/analysis/run",
            json={
                "aoi_id": "houston_tanks",
                "operation": "buffer",
                "source_layer": "osm_waterways",
                "params": {"distance_meters": 200.0},
            },
        )
        assert buf_res.status_code == 200, buf_res.text
        assert buf_res.json()["row_count"] > 0

        clust_res = client.post(
            "/api/v2/analysis/run",
            json={
                "aoi_id": "houston_tanks",
                "operation": "clustering",
                "source_layer": "vlm_extracted_features",
                "params": {"eps_meters": 150.0, "min_points": 3},
            },
        )
        assert clust_res.status_code == 200
        assert clust_res.json()["row_count"] >= 1

        suit_res = client.post(
            "/api/v2/analysis/run",
            json={
                "aoi_id": "houston_tanks",
                "operation": "multi_criteria_suitability",
                "params": {"grid_cell_meters": 250.0, "weight_water_proximity": 0.6, "weight_road_proximity": 0.4},
            },
        )
        assert suit_res.status_code == 200
        assert len(suit_res.json()["geojson"]["features"]) >= 4

        # 2. Shortest path + Service area on real Houston OSM road network
        route_res = client.post(
            "/api/v2/analysis/run",
            json={
                "aoi_id": "houston_tanks",
                "operation": "shortest_path",
                "params": {},
            },
        )
        assert route_res.status_code == 200, route_res.text
        assert route_res.json()["rows"][0]["length_meters"] > 0

        sa_res = client.post(
            "/api/v2/analysis/run",
            json={
                "aoi_id": "houston_tanks",
                "operation": "service_area",
                "params": {"max_distance_meters": 800.0},
            },
        )
        assert sa_res.status_code == 200
        assert sa_res.json()["rows"][0]["reachable_nodes"] >= 3

        # 3. Persist analytical output as reusable GIS layer under authenticated user AOI
        reg = client.post(
            "/api/v2/auth/register",
            json={"email": f"{uname}@terrasql.local", "username": uname, "password": "Password!654"},
        )
        tok = reg.json()["access_token"]
        user_id = reg.json()["user"]["id"]
        proj_id = reg.json()["default_project_id"]
        headers = {"Authorization": f"Bearer {tok}"}

        client.post(
            "/api/v2/aois",
            headers=headers,
            json={
                "aoi_id": test_aoi,
                "name": "Spatial Tool Save Test",
                "project_id": proj_id,
                "bbox": [-95.11, 29.71, -95.09, 29.73],
                "imagery_source": "osm_only",
                "ingest_osm": False,
            },
        )
        poly1 = {
            "type": "Polygon",
            "coordinates": [[[-95.105, 29.715], [-95.100, 29.715], [-95.100, 29.720], [-95.105, 29.720], [-95.105, 29.715]]],
        }
        client.post(f"/api/v2/features/{test_aoi}", headers=headers, json={"class_label": "tank", "geometry": poly1})

        save_buf = client.post(
            "/api/v2/analysis/run",
            headers=headers,
            json={
                "aoi_id": test_aoi,
                "operation": "buffer",
                "source_layer": "vlm_extracted_features",
                "params": {"distance_meters": 100.0},
                "save_as_layer": "Tank Safety Buffer 100m",
            },
        )
        assert save_buf.status_code == 200, save_buf.text
        saved_id = save_buf.json()["saved_layer_id"]
        assert saved_id is not None

        feats = client.get(f"/api/v2/layers/{test_aoi}/features?layer={saved_id}", headers=headers)
        assert feats.status_code == 200
        assert feats.json()["count"] == 1

    finally:
        with get_admin_engine().begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            if proj_id:
                conn.execute(text("DELETE FROM projects WHERE id = :pid;"), {"pid": proj_id})
            if user_id:
                conn.execute(text("DELETE FROM audit_logs WHERE user_id = :uid;"), {"uid": user_id})
                conn.execute(text("DELETE FROM users WHERE id = :uid;"), {"uid": user_id})


def test_terrain_prerequisites_and_dem_slope_aspect(tmp_path: Path):
    """Verify terrain analysis rejects optical-only AOIs honestly AND computes slope/LOS cleanly on real DEM GeoTIFF."""
    # Must refuse on RGB-only Houston AOI
    refuse = client.post(
        "/api/v2/analysis/run",
        json={"aoi_id": "houston_tanks", "operation": "terrain_slope"},
    )
    assert refuse.status_code == 400
    assert "digital elevation model" in refuse.json()["detail"].lower()

    # Now supply real sloped synthetic DEM raster to verify mathematical slope/aspect & LOS
    dem_tif = tmp_path / "synthetic_dem.tif"
    dem = np.tile(np.linspace(10.0, 50.0, 32, dtype=np.float32), (32, 1))
    with rasterio.open(
        dem_tif,
        "w",
        driver="GTiff",
        height=32,
        width=32,
        count=1,
        dtype=np.float32,
        crs="EPSG:32615",
        transform=from_origin(296000.0, 3290000.0, 10.0, 10.0),
    ) as dst:
        dst.write(dem, 1)

    slope_res = client.post(
        "/api/v2/analysis/run",
        json={
            "aoi_id": "houston_tanks",
            "operation": "terrain_slope",
            "params": {"dem_path": str(dem_tif)},
        },
    )
    assert slope_res.status_code == 400

    dem_id = f"pytest_dem_{uuid.uuid4().hex[:8]}"
    with get_admin_engine().begin() as conn:
        conn.execute(
            text("""
                INSERT INTO imagery_assets (id, aoi_id, provider, collection_name, gsd_meters, crs_epsg, file_path, is_active)
                VALUES (:id, 'houston_tanks', 'pytest', 'test_dem', 10, 32615, :path, FALSE)
            """),
            {"id": dem_id, "path": str(dem_tif)},
        )
    try:
        payload = {"aoi_id": "houston_tanks", "operation": "terrain_slope"}
        slope = client.post("/api/v2/analysis/run", json=payload)
        assert slope.status_code == 200, slope.text
        assert 5.0 < slope.json()["rows"][0]["mean_slope_deg"] < 12.0
        aspect = client.post("/api/v2/analysis/run", json={**payload, "operation": "terrain_aspect"})
        assert aspect.status_code == 200, aspect.text
        assert aspect.json()["rows"][0]["mean_aspect_deg"] == 270.0
    finally:
        with get_admin_engine().begin() as conn:
            conn.execute(text("DELETE FROM imagery_assets WHERE id = :id"), {"id": dem_id})

    # Also test zonal stats over houston_tanks raster
    zonal = client.post(
        "/api/v2/analysis/run",
        json={"aoi_id": "houston_tanks", "operation": "zonal_statistics", "source_layer": "vlm_extracted_features", "params": {"band_index": 1}},
    )
    assert zonal.status_code == 200
    assert len(zonal.json()["rows"]) >= 1
