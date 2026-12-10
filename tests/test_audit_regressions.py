from __future__ import annotations

import shutil
import sys
import uuid
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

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
from src.agent.schemas import QueryPlan
from src.agent.sql_generator import SQLGenerator
from src.agent.sql_guard import SQLGuard
from src.agent.tools import execute_validated_tool
from src.api.deps import redact_secrets
from src.api.main import app
from src.ingestion.validators import UploadValidationError, safe_extract_zip
from src.services.report_generator import generate_aoi_report
from src.spatial.advanced_ops import SpatialAnalysisValidationError, run_advanced_spatial_operation
from src.spatial.vector_ops import run_vector_spatial_operation
from src.vision.cache_utils import compute_extraction_cache_hash
from src.vision.tiled_inference import TiledInferenceEngine

client = TestClient(app, raise_server_exceptions=False)


def test_sqlguard_blocks_or_tautology_and_union_branch_bypass():
    """Verify SQLGuard enforces conjunctive AOI predicates per SELECT branch and blocks OR 1=1 / UNION bypasses."""
    bad_or = "SELECT id FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' OR 1=1"
    ok_or, err_or = SQLGuard.validate_postgis_sql(bad_or, required_aoi_id="houston_tanks")
    assert not ok_or and err_or is not None

    bad_union_cross = (
        "SELECT id FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' "
        "UNION SELECT id FROM vlm_extracted_features WHERE aoi_id = 'bengaluru_peenya'"
    )
    ok_u1, _ = SQLGuard.validate_postgis_sql(bad_union_cross, required_aoi_id="houston_tanks")
    assert not ok_u1

    bad_union_unscoped = (
        "SELECT id FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' "
        "UNION SELECT id FROM osm_buildings"
    )
    ok_u2, _ = SQLGuard.validate_postgis_sql(bad_union_unscoped, required_aoi_id="houston_tanks")
    assert not ok_u2

    good_cte = (
        "WITH wb AS (SELECT geom_utm FROM osm_waterways WHERE aoi_id = 'houston_tanks') "
        "SELECT DISTINCT t.id, ST_AsGeoJSON(t.geom_4326) AS geojson "
        "FROM vlm_extracted_features t JOIN wb ON ST_DWithin(t.geom_utm, wb.geom_utm, 500) "
        "WHERE t.aoi_id = 'houston_tanks'"
    )
    ok_cte, err_cte = SQLGuard.validate_postgis_sql(good_cte, required_aoi_id="houston_tanks")
    assert ok_cte, f"Valid CTE query failed SQLGuard: {err_cte}"


def test_security_endpoints_auth_rbac_and_validation_fixes():
    """Verify anon restrictions on imagery fetch, bookmarks, conversations, fly_to, and 422 handlers."""
    # 1. Anon STAC scene attach rejected
    r_stac = client.post(
        "/api/v2/imagery/houston_tanks/fetch-scene",
        json={"collection": "sentinel-2-l2a", "max_cloud_cover": 20.0},
    )
    assert r_stac.status_code in (401, 403)

    # 2. Anon bookmark create rejected
    r_bm = client.post(
        "/api/v2/bookmarks",
        json={"name": "Anon Test", "aoi_id": "houston_tanks", "lon": -95.2, "lat": 29.7},
    )
    assert r_bm.status_code in (401, 403)

    # 3. Anon conversations isolated
    r_convs = client.get("/api/v2/conversations")
    assert r_convs.status_code == 200
    assert r_convs.json()["conversations"] == []

    # 4. Malformed bbox / out-of-range tile band -> clean 422 (never HTTP 500)
    r_bad_bbox = client.get("/api/v2/layers/houston_tanks/features?layer=vlm_extracted_features&bbox=abc,1,2,3")
    assert r_bad_bbox.status_code == 422

    r_bad_band = client.get("/api/v2/tiles/img_houston_tanks_primary/preview.png?bands=99")
    assert r_bad_band.status_code == 422

    # 5. fly_to_location enforces target AOI access control
    from fastapi import HTTPException
    uid = uuid.uuid4().hex[:8]
    u1_id = None
    proj_id = None
    priv_aoi = f"pytest_priv_fly_{uid}"
    try:
        reg1 = client.post(
            "/api/v2/auth/register",
            json={"email": f"fly_{uid}@terrasql.local", "username": f"fly_{uid}", "password": "Password!123"},
        )
        assert reg1.status_code == 201
        tok1 = reg1.json()["access_token"]
        u1_id = reg1.json()["user"]["id"]
        proj_id = reg1.json()["default_project_id"]

        r_aoi = client.post(
            "/api/v2/aois",
            headers={"Authorization": f"Bearer {tok1}"},
            json={
                "aoi_id": priv_aoi,
                "name": "Private Fly Test",
                "project_id": proj_id,
                "bbox": [-95.11, 29.71, -95.105, 29.715],
                "imagery_source": "osm_only",
                "ingest_osm": False,
            },
        )
        assert r_aoi.status_code in (201, 202)
        with pytest.raises(HTTPException) as exc_info:
            execute_validated_tool(
                tool_name="fly_to_location",
                args={"aoi_id": priv_aoi},
                aoi_id="houston_tanks",
                user=None,
                confirmed=True,
            )
        assert exc_info.value.status_code in (401, 403)
    finally:
        shutil.rmtree(Path("data/aois") / priv_aoi, ignore_errors=True)
        with get_admin_engine().begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :a;"), {"a": priv_aoi})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :a;"), {"a": priv_aoi})
            if proj_id:
                conn.execute(text("DELETE FROM projects WHERE id = :p;"), {"p": proj_id})
            if u1_id:
                conn.execute(text("DELETE FROM audit_logs WHERE user_id = :u;"), {"u": u1_id})
                conn.execute(text("DELETE FROM users WHERE id = :u;"), {"u": u1_id})


def test_secret_redaction_and_invalid_llm_key_fails_loudly():
    """Verify Bearer/Groq redaction and explicit error reporting on LLM AuthenticationError."""
    raw = "Authorization: Bearer eyJhbGciOi.fake.token and gsk_AbCdEf12345"
    clean = redact_secrets(raw)
    assert "eyJhbGciOi" not in clean
    assert "gsk_AbCdEf12345" not in clean
    assert "[REDACTED]" in clean

    from openai import AuthenticationError
    mock_llm = MagicMock()
    resp_mock = MagicMock()
    resp_mock.status_code = 401
    mock_llm.generate_text.side_effect = AuthenticationError(
        message="Invalid API Key", response=resp_mock, body={"error": {"message": "Invalid API Key"}}
    )
    gen = SQLGenerator(llm_client=mock_llm)
    plan = QueryPlan(raw_query="How many storage tanks in houston_tanks?", aoi_id="houston_tanks")
    res = gen.generate_and_execute(plan)
    assert res.is_valid is False
    assert res.execution_error is not None and "authentication" in res.execution_error.lower()


def test_uint16_geotiff_detection_normalization_and_cache_hash_consistency(tmp_path: Path):
    """Verify uint16 GeoTIFF rasters normalize cleanly without PIL TypeError and cache hashes distinguish params."""
    tif = tmp_path / "uint16_scene.tif"
    arr = np.full((3, 64, 64), 2500, dtype=np.uint16)
    with rasterio.open(
        tif, "w", driver="GTiff", height=64, width=64, count=3, dtype=np.uint16,
        crs="EPSG:32615", transform=from_origin(280000.0, 3290000.0, 0.6, 0.6),
    ) as dst:
        dst.write(arr)

    engine = TiledInferenceEngine(tile_size=64, overlap=0, device="cpu")
    engine.gdino = MagicMock()
    engine.gdino.predict_boxes.return_value = []
    engine.sam = MagicMock()
    engine.remoteclip = MagicMock()

    res = engine.run_on_geotiff(geotiff_path=tif, target_label="storage tank", output_dir=tmp_path / "out")
    assert res["detections_count"] == 0

    h_default = compute_extraction_cache_hash("houston_tanks", "storage tank")
    h_custom_tol = compute_extraction_cache_hash("houston_tanks", "storage tank", simplify_tol=2.5)
    assert h_default != h_custom_tol


def test_zip_bomb_actual_byte_cap_and_vector_spatial_regressions(tmp_path: Path):
    """Verify actual ZIP extraction byte stream counter blocks spoofed headers and vector ops strip raw WKB."""
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.txt", b"A" * (512 * 1024))
    with pytest.raises(UploadValidationError):
        safe_extract_zip(bomb_zip, tmp_path / "dest", max_total_bytes=64 * 1024)

    res = run_vector_spatial_operation(
        aoi_id="houston_tanks",
        operation="area",
        source_layer="vlm_extracted_features",
    )
    assert res["row_count"] > 0
    assert "geom_utm" not in res["rows"][0]
    if res["geojson"]["features"]:
        assert "geom_utm" not in res["geojson"]["features"][0]["properties"]

    dens = run_vector_spatial_operation(
        aoi_id="houston_tanks",
        operation="density",
        source_layer="vlm_extracted_features",
        params={"grid_cell_meters": 250.0},
    )
    assert dens["row_count"] > 0
    assert "density_per_sqkm" in dens["rows"][0]

    with pytest.raises(SpatialAnalysisValidationError):
        run_advanced_spatial_operation(aoi_id="houston_tanks", operation="line_of_sight", params={"observer_lon": "nan"})


def test_report_xml_escaping_handles_angle_brackets():
    """Verify ReportLab XML escaping handles special characters in project titles cleanly."""
    out_path, _, _ = generate_aoi_report(
        aoi_id="houston_tanks",
        fmt="pdf",
        project_title="Audit <Risk & Compliance> Report 100% Verified",
    )
    try:
        assert out_path.exists()
        assert out_path.read_bytes()[:4] == b"%PDF"
    finally:
        out_path.unlink(missing_ok=True)


def test_project_members_email_privacy_enforced():
    """Verify BUG-13: non-owner collaborators cannot read other project members' private email addresses."""
    uid = uuid.uuid4().hex[:8]
    u1_id = None
    u2_id = None
    proj_id = None
    try:
        r1 = client.post(
            "/api/v2/auth/register",
            json={"email": f"owner_{uid}@terrasql.local", "username": f"owner_{uid}", "password": "Password!123"},
        )
        r2 = client.post(
            "/api/v2/auth/register",
            json={"email": f"viewer_{uid}@terrasql.local", "username": f"viewer_{uid}", "password": "Password!123"},
        )
        assert r1.status_code == 201 and r2.status_code == 201
        tok1 = r1.json()["access_token"]
        tok2 = r2.json()["access_token"]
        u1_id = r1.json()["user"]["id"]
        u2_id = r2.json()["user"]["id"]
        proj_id = r1.json()["default_project_id"]

        r_share = client.post(
            f"/api/v2/projects/{proj_id}/members",
            headers={"Authorization": f"Bearer {tok1}"},
            json={"identifier": f"viewer_{uid}", "permission": "viewer"},
        )
        assert r_share.status_code == 200

        # Owner sees all member emails
        owner_view = client.get(f"/api/v2/projects/{proj_id}", headers={"Authorization": f"Bearer {tok1}"})
        assert owner_view.status_code == 200
        owner_members = {m["username"]: m["email"] for m in owner_view.json()["members"]}
        assert owner_members[f"owner_{uid}"] == f"owner_{uid}@terrasql.local"
        assert owner_members[f"viewer_{uid}"] == f"viewer_{uid}@terrasql.local"

        # Viewer sees own email ONLY, never owner's private email
        viewer_view = client.get(f"/api/v2/projects/{proj_id}", headers={"Authorization": f"Bearer {tok2}"})
        assert viewer_view.status_code == 200
        viewer_members = {m["username"]: m["email"] for m in viewer_view.json()["members"]}
        assert viewer_members[f"viewer_{uid}"] == f"viewer_{uid}@terrasql.local"
        assert viewer_members[f"owner_{uid}"] == ""
    finally:
        with get_admin_engine().begin() as conn:
            if proj_id:
                conn.execute(text("DELETE FROM projects WHERE id = :p;"), {"p": proj_id})
            for u in (u1_id, u2_id):
                if u:
                    conn.execute(text("DELETE FROM projects WHERE owner_id = :u;"), {"u": u})
                    conn.execute(text("DELETE FROM audit_logs WHERE user_id = :u;"), {"u": u})
                    conn.execute(text("DELETE FROM users WHERE id = :u;"), {"u": u})
