from __future__ import annotations

import shutil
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
from src.imagery.spectral import compute_imagery_change_detection, infer_band_map

client = TestClient(app)


def test_change_detection_uses_all_rgb_bands_and_excludes_nodata(tmp_path: Path):
    before = tmp_path / "before.tif"
    after = tmp_path / "after.tif"
    profile = dict(
        driver="GTiff", width=4, height=4, count=3, dtype="uint16",
        crs="EPSG:32643", transform=from_origin(772500, 1441500, 10, 10), nodata=65535,
    )
    initial = np.full((3, 4, 4), 100, dtype=np.uint16)
    changed = initial.copy()
    changed[2] += 90
    changed[:, 0] = profile["nodata"]
    for path, values in ((before, initial), (after, changed)):
        with rasterio.open(path, "w", **profile) as dst:
            dst.write(values)
    result = compute_imagery_change_detection(before, after, "rgb_radiometric", tmp_path)
    assert result["mean_delta"] == 30.0
    assert result["gain_area_sqm"] == 1200.0
    assert result["gain_pct"] == 100.0


def test_alpha_is_not_near_infrared(tmp_path: Path):
    path = tmp_path / "rgba.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=4, count=4, dtype="uint8",
        crs="EPSG:32643", transform=from_origin(772500, 1441500, 10, 10),
    ) as dst:
        dst.colorinterp = tuple(
            rasterio.enums.ColorInterp[name] for name in ("red", "green", "blue", "alpha")
        )
        dst.write(np.full((4, 4, 4), 255, dtype=np.uint8))
    bands = infer_band_map(path, band_names=["Red", "Green", "Blue", "NIR"])
    assert bands == {"red": 1, "green": 2, "blue": 3}


def test_spectral_guard_rejects_rgb_ndvi_and_computes_real_multispectral_change(tmp_path: Path):
    """Verify scientific spectral index guards block NDVI on RGB imagery AND compute CRS-aligned delta NDVI on multispectral imagery."""
    # 1. Optical 3-band RGB imagery (houston_tanks) MUST reject NDVI with 400
    list_res = client.get("/api/v2/imagery/houston_tanks")
    assert list_res.status_code == 200
    assert "img_houston_tanks_primary" in [s["id"] for s in list_res.json()["scenes"]]

    rgb_ndvi = client.post(
        "/api/v2/imagery/img_houston_tanks_primary/spectral-index",
        json={"index": "NDVI"},
    )
    assert rgb_ndvi.status_code == 400
    assert "NIR" in rgb_ndvi.json()["detail"].upper()

    # 2. Register a synthetic 5-band Sentinel-2 style AOI (Red, Green, Blue, NIR, SWIR1) across 2 dates
    uid = uuid.uuid4().hex[:8]
    uname = f"ms_{uid}"
    test_aoi = f"pytest_ms_{uid}"
    user_id = None
    proj_id = None

    try:
        reg = client.post(
            "/api/v2/auth/register",
            json={"email": f"{uname}@terrasql.local", "username": uname, "password": "Password!999"},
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
                "name": "Multispectral Change Area",
                "project_id": proj_id,
                "bbox": [77.51, 13.02, 77.52, 13.03],
                "imagery_source": "osm_only",
                "ingest_osm": False,
            },
        )

        def _write_5band(path: Path, red_val: int, nir_val: int) -> str:
            stack = np.zeros((5, 32, 32), dtype=np.uint16)
            stack[0] = red_val   # Band 1 Red
            stack[1] = 800       # Band 2 Green
            stack[2] = 600       # Band 3 Blue
            stack[3] = nir_val   # Band 4 NIR
            stack[4] = 1200      # Band 5 SWIR1
            with rasterio.open(
                path,
                "w",
                driver="GTiff",
                height=32,
                width=32,
                count=5,
                dtype=np.uint16,
                crs="EPSG:32643",
                transform=from_origin(772500.0, 1441500.0, 10.0, 10.0),
            ) as dst:
                dst.write(stack)
                dst.descriptions = ("B04 Red", "B03 Green", "B02 Blue", "B08 NIR", "B11 SWIR1")
            with open(path, "rb") as f:
                up = client.post(
                    f"/api/v2/aois/{test_aoi}/upload/geotiff",
                    headers=headers,
                    files={"file": (path.name, f, "image/tiff")},
                )
            assert up.status_code == 200
            return up.json()["imagery_id"]

        before_id = _write_5band(tmp_path / "t1.tif", red_val=600, nir_val=2400)  # healthy veg NDVI ~ +0.60
        after_id = _write_5band(tmp_path / "t2.tif", red_val=1600, nir_val=1600)   # cleared soil NDVI = 0.0

        # NDVI check on t1
        ndvi_res = client.post(
            f"/api/v2/imagery/{before_id}/spectral-index",
            headers=headers,
            json={"index": "NDVI"},
        )
        assert ndvi_res.status_code == 200, ndvi_res.text
        assert abs(ndvi_res.json()["stats"]["mean"] - 0.6) < 0.02

        # False Color IR composite PNG check
        fc_res = client.get(f"/api/v2/imagery/{before_id}/composite.png?preset=false_color_ir", headers=headers)
        assert fc_res.status_code == 200
        assert len(fc_res.content) > 100

        # Vegetation Loss Change Detection check (t2 NDVI=0.0 minus t1 NDVI=0.6 = -0.6 -> 100% loss)
        chg_res = client.post(
            f"/api/v2/imagery/{test_aoi}/change-detection",
            headers=headers,
            json={"before_imagery_id": before_id, "after_imagery_id": after_id, "mode": "vegetation_change"},
        )
        assert chg_res.status_code == 200, chg_res.text
        assert chg_res.json()["loss_pct"] == 100.0
        assert abs(chg_res.json()["mean_delta"] - (-0.6)) < 0.02

    finally:
        for d in (
            Path("data/uploads") / test_aoi,
            Path("data/aois") / test_aoi,
            Path("outputs") / test_aoi,
        ):
            shutil.rmtree(d, ignore_errors=True)
        with get_admin_engine().begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            if proj_id:
                conn.execute(text("DELETE FROM projects WHERE id = :pid;"), {"pid": proj_id})
            if user_id:
                conn.execute(text("DELETE FROM audit_logs WHERE user_id = :uid;"), {"uid": user_id})
                conn.execute(text("DELETE FROM users WHERE id = :uid;"), {"uid": user_id})
