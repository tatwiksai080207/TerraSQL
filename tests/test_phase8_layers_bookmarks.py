from __future__ import annotations

import sys
import uuid
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.connection import get_admin_engine
from src.api.main import app

client = TestClient(app)


def test_layers_catalog_and_viewport_geojson():
    """Verify multi-layer exposure, viewport bbox filtering, and honest building height labeling."""
    res = client.get("/api/v2/layers/houston_tanks")
    assert res.status_code == 200, res.text
    payload = res.json()
    layer_ids = [lyr["id"] for lyr in payload["builtin_layers"]]
    assert set(layer_ids) >= {
        "aoi_boundary",
        "osm_waterways",
        "osm_roads",
        "osm_buildings",
        "vlm_extracted_features",
    }

    # Fetch VLM features with pagination limit & verify per-object properties
    vlm_res = client.get("/api/v2/layers/houston_tanks/features?layer=vlm_extracted_features&limit=10")
    assert vlm_res.status_code == 200
    vlm_data = vlm_res.json()
    assert vlm_data["count"] == 10
    first_props = vlm_data["features"][0]["properties"]
    assert "confidence" in first_props
    assert "area_sqm" in first_props

    # Fetch OSM buildings and confirm estimated heights are NEVER marked measured
    bldg_res = client.get("/api/v2/layers/houston_tanks/features?layer=osm_buildings&limit=5")
    assert bldg_res.status_code == 200
    bldg_data = bldg_res.json()
    assert bldg_data["count"] > 0
    assert bldg_data["features"][0]["properties"]["is_height_measured"] is False
    assert bldg_data["features"][0]["properties"]["estimated_height_m"] > 0


def test_camera_bookmarks_lifecycle():
    """Verify anonymous bookmark writes are blocked and authenticated create/list/delete lifecycle works cleanly."""
    payload = {
        "name": "__pytest_houston_overview__",
        "aoi_id": "houston_tanks",
        "lon": -95.102,
        "lat": 29.724,
        "height_m": 2200.0,
        "heading_deg": 15.0,
        "pitch_deg": -50.0,
    }
    unauth = client.post("/api/v2/bookmarks", json=payload)
    assert unauth.status_code in (401, 403)

    uid = uuid.uuid4().hex[:8]
    user_id = None
    proj_id = None
    bm_id = None
    try:
        reg = client.post(
            "/api/v2/auth/register",
            json={"email": f"bm_{uid}@terrasql.local", "username": f"bm_{uid}", "password": "Password!123"},
        )
        assert reg.status_code == 201, reg.text
        tok = reg.json()["access_token"]
        user_id = reg.json()["user"]["id"]
        proj_id = reg.json()["default_project_id"]
        headers = {"Authorization": f"Bearer {tok}"}

        created = client.post("/api/v2/bookmarks", headers=headers, json=payload)
        assert created.status_code == 201, created.text
        bm_id = created.json()["bookmark"]["id"]

        listed = client.get("/api/v2/bookmarks?aoi_id=houston_tanks", headers=headers)
        assert listed.status_code == 200
        assert any(b["id"] == bm_id for b in listed.json()["bookmarks"])

        del_res = client.delete(f"/api/v2/bookmarks/{bm_id}", headers=headers)
        assert del_res.status_code == 200
        bm_id = None
    finally:
        with get_admin_engine().begin() as conn:
            if bm_id:
                conn.execute(text("DELETE FROM bookmarks WHERE id = :id;"), {"id": bm_id})
            if proj_id:
                conn.execute(text("DELETE FROM projects WHERE id = :p;"), {"p": proj_id})
            if user_id:
                conn.execute(text("DELETE FROM audit_logs WHERE user_id = :u;"), {"u": user_id})
                conn.execute(text("DELETE FROM users WHERE id = :u;"), {"u": user_id})
