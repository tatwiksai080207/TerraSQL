from __future__ import annotations

import shutil
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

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
from src.auth.dependencies import AuthenticatedUser, get_current_user
from src.workers.job_store import complete_job, create_job, fail_job, get_job, request_cancel_job, update_job_progress

client = TestClient(app)


def test_cancelled_job_ignores_late_worker_updates():
    job_id = create_job("pytest_cancelled_job", aoi_id="houston_tanks")["id"]
    try:
        assert request_cancel_job(job_id)["status"] == "cancelled"
        update_job_progress(job_id, "late-progress", 50)
        complete_job(job_id, {"unexpected": True})
        fail_job(job_id, "late failure")
        job = get_job(job_id)
        assert (job["status"], job["stage"], job["progress_pct"]) == ("cancelled", "cancelled", 0)
        assert job["result"] == {}
        assert job["error_message"] is None
    finally:
        with get_admin_engine().begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})


def test_detection_cache_inspection_and_feature_curation_workflow(tmp_path: Path, monkeypatch):
    """Verify async multi-class detection dispatch, review workflow, manual polygon CRUD, deduplicate, and cache invalidation."""
    uid = uuid.uuid4().hex[:8]
    uname = f"det_{uid}"
    test_aoi = f"pytest_det_{uid}"
    user_id = None
    proj_id = None
    jid = None

    try:
        reg = client.post(
            "/api/v2/auth/register",
            json={"email": f"{uname}@terrasql.local", "username": uname, "password": "Password!321"},
        )
        assert reg.status_code == 201
        tok = reg.json()["access_token"]
        user_id = reg.json()["user"]["id"]
        proj_id = reg.json()["default_project_id"]
        headers = {"Authorization": f"Bearer {tok}"}

        # 1. Create lightweight AOI + upload synthetic GeoTIFF
        client.post(
            "/api/v2/aois",
            headers=headers,
            json={
                "aoi_id": test_aoi,
                "name": "Detection Workflow Test AOI",
                "project_id": proj_id,
                "bbox": [77.51, 13.02, 77.52, 13.03],
                "imagery_source": "osm_only",
                "ingest_osm": False,
            },
        )
        tif_path = tmp_path / "peenya_chip.tif"
        arr = np.full((3, 64, 64), 100, dtype=np.uint8)
        with rasterio.open(
            tif_path,
            "w",
            driver="GTiff",
            height=64,
            width=64,
            count=3,
            dtype=rasterio.uint8,
            crs="EPSG:32643",
            transform=from_origin(772500.0, 1441500.0, 0.5, 0.5),
        ) as dst:
            dst.write(arr)
        with open(tif_path, "rb") as f:
            up = client.post(f"/api/v2/aois/{test_aoi}/upload/geotiff", headers=headers, files={"file": ("chip.tif", f, "image/tiff")})
        assert up.status_code == 200

        # 2. Manual polygon creation + edit geometry + approve review status + deduplicate
        poly1 = {
            "type": "Polygon",
            "coordinates": [[[77.512, 13.022], [77.514, 13.022], [77.514, 13.024], [77.512, 13.024], [77.512, 13.022]]],
        }
        c1 = client.post(
            f"/api/v2/features/{test_aoi}",
            headers=headers,
            json={"class_label": "warehouse", "geometry": poly1, "confidence": 0.92},
        )
        assert c1.status_code == 201
        fid1 = c1.json()["feature_id"]

        # Nearly identical overlapping lower-confidence duplicate
        c2 = client.post(
            f"/api/v2/features/{test_aoi}",
            headers=headers,
            json={"class_label": "warehouse", "geometry": poly1, "confidence": 0.55},
        )
        assert c2.status_code == 201
        fid2 = c2.json()["feature_id"]

        # Review edit on fid1
        upd = client.patch(
            f"/api/v2/features/{fid1}",
            headers=headers,
            json={"review_status": "approved", "class_label": "warehouses"},
        )
        assert upd.status_code == 200

        # Deduplicate keeps fid1 (higher confidence 0.92) and removes fid2
        dedup = client.post(f"/api/v2/features/{test_aoi}/deduplicate", headers=headers)
        assert dedup.status_code == 200
        assert dedup.json()["removed_count"] == 1

        listed = client.get(f"/api/v2/features/{test_aoi}", headers=headers)
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        assert listed.json()["features"][0]["id"] == fid1
        assert listed.json()["features"][0]["class_label"] == "warehouse"

        # 3. Inspect existing Houston cache logs and verify async detection cache-hit job on houston_tanks
        cache_res = client.get("/api/v2/detection/cache/houston_tanks")
        assert cache_res.status_code == 200
        assert len(cache_res.json()["entries"]) >= 1

        # Cache-hit fast async job on houston_tanks storage tank (zero GPU recomputation)
        detection = {"aoi_id": "houston_tanks", "target_labels": ["storage tank"]}
        assert client.post("/api/v2/detection/run", json=detection).status_code == 401
        assert client.post("/api/v2/detection/run", json=detection, headers=headers).status_code == 403
        admin = AuthenticatedUser(id=user_id, email=f"{uname}@terrasql.local", username=uname, role="admin")
        with monkeypatch.context() as overrides:
            overrides.setitem(app.dependency_overrides, get_current_user, lambda: admin)
            det_job = client.post("/api/v2/detection/run", json=detection)
        assert det_job.status_code == 202
        jid = det_job.json()["job"]["id"]

        final_job = None
        for _ in range(40):
            jr = client.get(f"/api/v2/jobs/{jid}")
            assert jr.status_code == 200
            final_job = jr.json()["job"]
            if final_job["status"] in ("completed", "failed"):
                break
            time.sleep(0.15)
        assert final_job and final_job["status"] == "completed"
        assert final_job["result"]["tasks"][0]["cache_hit"] is True

        # Clean delete feature
        assert client.delete(f"/api/v2/features/{fid1}", headers=headers).status_code == 200

    finally:
        for d in (
            Path("data/uploads") / test_aoi,
            Path("data/aois") / test_aoi,
            Path("outputs") / test_aoi,
            Path("outputs/crops") / test_aoi,
        ):
            shutil.rmtree(d, ignore_errors=True)
        eng = get_admin_engine()
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :aoi OR id = :jid;"), {"aoi": test_aoi, "jid": jid})
            conn.execute(text("DELETE FROM vlm_extracted_features WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :aoi;"), {"aoi": test_aoi})
            if proj_id:
                conn.execute(text("DELETE FROM projects WHERE id = :pid;"), {"pid": proj_id})
            if user_id:
                conn.execute(text("DELETE FROM audit_logs WHERE user_id = :uid;"), {"uid": user_id})
                conn.execute(text("DELETE FROM users WHERE id = :uid;"), {"uid": user_id})
