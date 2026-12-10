from __future__ import annotations
import sys
import uuid
from pathlib import Path
import fiona
import geopandas as gpd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

# Ensure project root is in python path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.api.main import app
from db.connection import get_admin_engine
from src.auth.dependencies import AuthenticatedUser, get_current_user
from src.config import settings

client = TestClient(app)


def test_api_offline_query_counts_existing_features(monkeypatch):
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")

    count = client.post("/api/query", json={
        "aoi_id": "houston_tanks",
        "query": "How many storage tanks exist in houston_tanks?",
    })
    assert count.status_code == 200
    assert count.json()["scalar_result"] >= 80

    unsupported = client.post("/api/query", json={
        "aoi_id": "houston_tanks",
        "query": "How many storage tanks are within 150m of a waterway?",
    })
    assert unsupported.status_code == 200
    assert unsupported.json()["scalar_result"] is None
    assert "language model is unavailable" in unsupported.json()["execution_error"]


def test_api_health_and_list_aois():
    """Verify FastAPI health check and AOI catalog endpoint."""
    # 1. Health check
    h_resp = client.get("/health")
    assert h_resp.status_code == 200
    assert h_resp.json()["status"] == "healthy"

    # 2. List AOIs
    aois_resp = client.get("/api/aois")
    assert aois_resp.status_code == 200
    aois = aois_resp.json()
    assert isinstance(aois, list)
    assert len(aois) >= 2

    aoi_ids = [a["aoi_id"] for a in aois]
    assert "houston_tanks" in aoi_ids
    assert "bengaluru_peenya" in aoi_ids

    houston = next(a for a in aois if a["aoi_id"] == "houston_tanks")
    assert houston["utm_epsg"] == 32615
    assert houston["counts"]["waterways"] > 0
    assert houston["counts"]["roads"] > 0
    assert houston["counts"]["vlm_features"] > 0
    print(f"\nAOI Catalog: found {len(aois)} study areas. Houston layers: {houston['counts']}")


def test_api_execute_spatial_query():
    """Verify natural language query execution with telemetry and GeoJSON response."""
    payload = {
        "query": "Find all storage tanks within 500 meters of waterways",
        "aoi_id": "houston_tanks",
        "cleaning_mode": "python_morph",
    }
    resp = client.post("/api/query", json=payload)
    assert resp.status_code == 200
    data = resp.json()

    # Query Plan
    assert data["aoi_id"] == "houston_tanks"
    assert "osm_waterways" in data["plan"]["known_osm_layers"]
    assert data["plan"]["requires_vlm"] is False  # Cache hit

    # Generated SQL
    assert "houston_tanks" in data["sql"]
    assert "geom_utm" in data["sql"]

    # Result rows and GeoJSON
    assert data["row_count"] > 0
    assert data["geojson"]["type"] == "FeatureCollection"
    assert len(data["geojson"]["features"]) == data["row_count"]

    # Telemetry exposure
    assert data["total_latency_ms"] > 0.0
    assert data["llm_latency_ms"] >= 0.0
    assert data["postgis_latency_ms"] > 0.0

    # Association rules
    assert len(data["association_rules"]) > 0
    print(f"\nAPI Query Test passed: {data['row_count']} features returned in {data['total_latency_ms']:.1f} ms (LLM: {data['llm_latency_ms']:.1f} ms, DB: {data['postgis_latency_ms']:.1f} ms)")


def test_api_geopackage_export(tmp_path: Path):
    """Verify multi-layer QGIS GeoPackage export and inspect layer geometries."""
    resp = client.get("/api/export/gpkg/houston_tanks")
    assert resp.status_code == 200
    assert "application/geopackage" in resp.headers["content-type"]

    gpkg_file = tmp_path / "houston_exported.gpkg"
    with open(gpkg_file, "wb") as f:
        f.write(resp.content)

    assert gpkg_file.exists()
    assert gpkg_file.stat().st_size > 0

    # Inspect layers using fiona
    layers = fiona.listlayers(str(gpkg_file))
    print(f"\nExported GeoPackage layers: {layers}")

    expected_layers = [
        "aoi_boundary",
        "osm_waterways",
        "osm_roads",
        "osm_buildings",
        "vlm_extracted_features",
    ]
    for exp_layer in expected_layers:
        assert exp_layer in layers, f"Layer '{exp_layer}' missing from exported GeoPackage."

        # Verify layer can be read cleanly by geopandas
        gdf = gpd.read_file(gpkg_file, layer=exp_layer)
        assert len(gdf) > 0, f"Layer '{exp_layer}' is empty."
        assert all(gdf.geometry.is_valid), f"Layer '{exp_layer}' contains invalid geometries."

    print(f"GeoPackage verification passed: All 5 layers present, valid, and QGIS-ready.")


def test_api_create_aoi(monkeypatch):
    """Verify registering a new AOI via REST API."""
    payload = {
        "aoi_id": f"pytest_gulf_solar_{uuid.uuid4().hex[:8]}",
        "name": "Gulf Solar Test Facility",
        "bbox": [-95.10, 29.80, -95.05, 29.85],
    }
    assert client.post("/api/aois/create", json=payload).status_code == 401
    admin = AuthenticatedUser(id="pytest-admin", email="admin@test.local", username="admin", role="admin")
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: admin)
    resp = client.post("/api/aois/create", json=payload)
    try:
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        assert data["utm_epsg"] == 32615
        assert client.post("/api/aois/create", json=payload).status_code == 409
        assert client.post("/api/v2/aois", json=payload).status_code == 409
    finally:
        with get_admin_engine().begin() as conn:
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :id"), {"id": payload["aoi_id"]})
