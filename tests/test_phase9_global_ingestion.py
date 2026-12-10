from __future__ import annotations

import json
import shutil
import sys
import time
import uuid
import zipfile
from pathlib import Path

import numpy as np
import pytest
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


def test_geocode_coordinate_parser_and_bounds():
    """Verify zero-dependency coordinate parser inside global geocoder endpoint."""
    res = client.get("/api/v2/geocode?q=13.0285,%2077.5150")
    assert res.status_code == 200
    data = res.json()
    assert len(data["results"]) == 1
    hit = data["results"][0]
    assert abs(hit["lat"] - 13.0285) < 1e-4
    assert abs(hit["lon"] - 77.5150) < 1e-4
    assert len(hit["bbox"]) == 4


def test_rio_tiler_metadata_preview_and_xyz_tile():
    """Verify rio-tiler serves metadata, preview PNG, and XYZ tile from real houston_tanks GeoTIFF."""
    meta_res = client.get("/api/v2/tiles/img_houston_tanks_primary/metadata")
    assert meta_res.status_code == 200, meta_res.text
    meta = meta_res.json()
    assert meta["aoi_id"] == "houston_tanks"
    assert meta["band_count"] >= 3
    assert len(meta["bbox_4326"]) == 4

    prev_res = client.get("/api/v2/tiles/img_houston_tanks_primary/preview.png")
    assert prev_res.status_code == 200
    assert prev_res.headers["content-type"] == "image/png"
    assert len(prev_res.content) > 500

    # Calculate center tile at zoom 16 for Houston bounds
    import math
    lon = (meta["bbox_4326"][0] + meta["bbox_4326"][2]) / 2.0
    lat = (meta["bbox_4326"][1] + meta["bbox_4326"][3]) / 2.0
    z = 16
    n = 2**z
    xtile = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)

    tile_res = client.get(f"/api/v2/tiles/img_houston_tanks_primary/{z}/{xtile}/{ytile}.png")
    assert tile_res.status_code == 200
    assert tile_res.headers["content-type"] == "image/png"
    assert len(tile_res.content) > 100


def test_async_global_aoi_upload_and_vector_layer_lifecycle(tmp_path: Path):
    """Verify authenticated global AOI async creation, GeoTIFF upload, GeoJSON upload, and cleanup."""
    uid = uuid.uuid4().hex[:8]
    uname = f"ing_{uid}"
    test_aoi = f"pytest_aoi_{uid}"
    user_id = None
    proj_id = None

    try:
        reg = client.post(
            "/api/v2/auth/register",
            json={"email": f"{uname}@terrasql.local", "username": uname, "password": "Password!789"},
        )
        assert reg.status_code == 201
        tok = reg.json()["access_token"]
        user_id = reg.json()["user"]["id"]
        proj_id = reg.json()["default_project_id"]
        headers = {"Authorization": f"Bearer {tok}"}

        # 1. Quota violation check (massive bbox rejected with 400)
        too_big = client.post(
            "/api/v2/aois",
            headers=headers,
            json={
                "aoi_id": f"{test_aoi}_big",
                "name": "Oversized",
                "project_id": proj_id,
                "bbox": [77.0, 12.0, 79.0, 14.0],
                "imagery_source": "osm_only",
            },
        )
        assert too_big.status_code == 400

        # 2. Valid async AOI in Rotterdam port (EPSG:32631), skip OSM download so test runs deterministically offline
        created = client.post(
            "/api/v2/aois",
            headers=headers,
            json={
                "aoi_id": test_aoi,
                "name": "Rotterdam Test Terminal",
                "project_id": proj_id,
                "bbox": [4.28, 51.88, 4.29, 51.89],
                "imagery_source": "osm_only",
                "ingest_osm": False,
            },
        )
        assert created.status_code == 202, created.text
        body = created.json()
        assert body["utm_epsg"] == 32631
        job_id = body["job"]["id"]

        # Poll job until completion (usually <1s since ingest_osm=False)
        final_job = None
        for _ in range(30):
            j_res = client.get(f"/api/v2/jobs/{job_id}", headers=headers)
            assert j_res.status_code == 200
            final_job = j_res.json()["job"]
            if final_job["status"] in ("completed", "failed"):
                break
            time.sleep(0.15)
        assert final_job and final_job["status"] == "completed"

        st_res = client.get(f"/api/v2/aois/{test_aoi}/status", headers=headers)
        assert st_res.status_code == 200
        assert st_res.json()["status"] == "ready"

        # 3. Upload custom GeoTIFF for this AOI
        tif_path = tmp_path / "rotterdam_rgb.tif"
        arr = np.full((3, 64, 64), 120, dtype=np.uint8)
        with rasterio.open(
            tif_path,
            "w",
            driver="GTiff",
            height=64,
            width=64,
            count=3,
            dtype=rasterio.uint8,
            crs="EPSG:32631",
            transform=from_origin(588000.0, 5749000.0, 0.5, 0.5),
        ) as dst:
            dst.write(arr)

        with open(tif_path, "rb") as f:
            up_tif = client.post(
                f"/api/v2/aois/{test_aoi}/upload/geotiff",
                headers=headers,
                files={"file": ("rotterdam_rgb.tif", f, "image/tiff")},
            )
        assert up_tif.status_code == 200, up_tif.text
        img_id = up_tif.json()["imagery_id"]

        # Verify uploaded GeoTIFF serves preview PNG via rio-tiler immediately
        p_res = client.get(f"/api/v2/tiles/{img_id}/preview.png", headers=headers)
        assert p_res.status_code == 200
        assert len(p_res.content) > 50

        # 4. Upload custom GeoJSON vector overlay
        gj = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"zone": "Terminal A"},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[4.282, 51.882], [4.285, 51.882], [4.285, 51.885], [4.282, 51.885], [4.282, 51.882]]],
                    },
                }
            ],
        }
        gj_path = tmp_path / "zones.geojson"
        gj_path.write_text(json.dumps(gj), encoding="utf-8")
        with open(gj_path, "rb") as f:
            up_vec = client.post(
                f"/api/v2/aois/{test_aoi}/upload/vector",
                headers=headers,
                data={"layer_name": "port_zones"},
                files={"file": ("zones.geojson", f, "application/geo+json")},
            )
        assert up_vec.status_code == 200, up_vec.text
        layer_id = up_vec.json()["layer_id"]
        assert up_vec.json()["feature_count"] == 1

        # Verify custom layer appears in layer catalog and streams features
        lyr_feats = client.get(
            f"/api/v2/layers/{test_aoi}/features?layer={layer_id}",
            headers=headers,
        )
        assert lyr_feats.status_code == 200
        assert lyr_feats.json()["count"] == 1

        # Clean delete via API
        del_aoi = client.delete(f"/api/v2/aois/{test_aoi}", headers=headers)
        assert del_aoi.status_code == 200

    finally:
        for d in (
            Path("data/uploads") / test_aoi,
            Path("data/aois") / test_aoi,
            Path("outputs") / test_aoi,
        ):
            shutil.rmtree(d, ignore_errors=True)
        eng = get_admin_engine()
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            if proj_id:
                conn.execute(text("DELETE FROM projects WHERE id = :pid;"), {"pid": proj_id})
            if user_id:
                conn.execute(text("DELETE FROM audit_logs WHERE user_id = :uid;"), {"uid": user_id})
                conn.execute(text("DELETE FROM users WHERE id = :uid;"), {"uid": user_id})
