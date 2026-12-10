from __future__ import annotations

import json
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
from shapely.geometry import box
from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.connection import get_admin_engine, get_readonly_engine
from src.agent.association_miner import SpatialAssociationRuleMiner
from src.agent.orchestrator import GeoAgentOrchestrator, _extract_distance_meters
from src.agent.query_planner import QueryPlanner
from src.agent.schemas import QueryPlan
from src.agent.sql_generator import SQLGenerator
from src.agent.sql_guard import SQLGuard
from src.api.main import app
from src.config import resolve_grass_bin
from src.ingestion.crs_utils import get_utm_epsg
from src.ingestion.validators import (
    UploadValidationError,
    safe_extract_zip,
    validate_aoi_bbox,
    validate_geotiff_upload,
)
from src.topology.grass_cleaner import GrassTopologyCleaner
from src.topology.postgis_ingestor import PostGISTopologyIngestor
from src.vision.cache_utils import compute_extraction_cache_hash, normalize_class_label
from src.workers.locks import acquire_gpu_lock, get_gpu_lock_status

client = TestClient(app)


def test_alembic_schema_and_readonly_isolation():
    """Verify Alembic migrations preserved historical AOI features and locked down sensitive tables."""
    admin_eng = get_admin_engine()
    ro_eng = get_readonly_engine()

    with admin_eng.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
        assert rev in (
            "0001_terrasql_2_platform",
            "0002_lockdown_reader_privileges",
            "0003_sync_cache_imagery_ids",
        )

        houston_tanks = conn.execute(
            text("SELECT count(*) FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' AND class_label = 'storage tank';")
        ).scalar()
        assert houston_tanks >= 80

    with ro_eng.connect() as rc:
        for sensitive in ("users", "audit_logs", "conversations", "projects"):
            with pytest.raises(Exception):
                rc.execute(text(f"SELECT count(*) FROM {sensitive};")).fetchall()
            rc.rollback()


def test_auth_rbac_project_isolation_and_cleanup():
    """Verify real JWT registration, login, project ownership enforcement, and clean teardown."""
    uid1 = uuid.uuid4().hex[:8]
    uid2 = uuid.uuid4().hex[:8]
    u1_email = f"pytest_{uid1}@terrasql.local"
    u2_email = f"pytest_{uid2}@terrasql.local"
    u1_name = f"u1_{uid1}"
    u2_name = f"u2_{uid2}"
    proj_id = None

    try:
        r1 = client.post(
            "/api/v2/auth/register",
            json={"email": u1_email, "username": u1_name, "password": "Password!123", "full_name": "Tester One"},
        )
        assert r1.status_code == 201, r1.text
        d1 = r1.json()
        assert d1["user"]["role"] == "user"
        tok1 = d1["access_token"]
        user1_id = d1["user"]["id"]
        default_proj_1 = d1["default_project_id"]

        r2 = client.post(
            "/api/v2/auth/register",
            json={"email": u2_email, "username": u2_name, "password": "Password!456", "full_name": "Tester Two"},
        )
        assert r2.status_code == 201, r2.text
        d2 = r2.json()
        tok2 = d2["access_token"]
        user2_id = d2["user"]["id"]
        default_proj_2 = d2["default_project_id"]

        # Create private project owned by user 1
        cp = client.post(
            "/api/v2/projects",
            headers={"Authorization": f"Bearer {tok1}"},
            json={"name": "Private Port Audit", "description": "Restricted"},
        )
        assert cp.status_code == 201, cp.text
        proj_id = cp.json()["project"]["id"]

        # User 2 cannot read private project -> 403
        denied = client.get(f"/api/v2/projects/{proj_id}", headers={"Authorization": f"Bearer {tok2}"})
        assert denied.status_code == 403

        # User 1 shares with User 2 as viewer -> User 2 can read, still cannot mutate (403)
        sh = client.post(
            f"/api/v2/projects/{proj_id}/members",
            headers={"Authorization": f"Bearer {tok1}"},
            json={"identifier": u2_name, "permission": "viewer"},
        )
        assert sh.status_code == 200
        allowed_read = client.get(f"/api/v2/projects/{proj_id}", headers={"Authorization": f"Bearer {tok2}"})
        assert allowed_read.status_code == 200
        denied_edit = client.patch(
            f"/api/v2/projects/{proj_id}",
            headers={"Authorization": f"Bearer {tok2}"},
            json={"name": "Hacked Title"},
        )
        assert denied_edit.status_code == 403

        # Login endpoint check
        login_res = client.post("/api/v2/auth/login", json={"identifier": u1_name, "password": "Password!123"})
        assert login_res.status_code == 200
        assert login_res.json()["user"]["username"] == u1_name

    finally:
        admin_eng = get_admin_engine()
        with admin_eng.begin() as conn:
            for pid in (proj_id, locals().get("default_proj_1"), locals().get("default_proj_2")):
                if pid:
                    conn.execute(text("DELETE FROM projects WHERE id = :pid;"), {"pid": pid})
            for u_id in (locals().get("user1_id"), locals().get("user2_id")):
                if u_id:
                    conn.execute(text("DELETE FROM audit_logs WHERE user_id = :uid;"), {"uid": u_id})
                    conn.execute(text("DELETE FROM users WHERE id = :uid;"), {"uid": u_id})


def test_sqlguard_v2_adversarial_and_aoi_scope():
    """Verify dangerous Postgres functions, schemas, and cross-tenant AOI escapes are blocked."""
    bad_queries = [
        "SELECT pg_sleep(10) FROM aois;",
        "SELECT pg_read_file('/etc/passwd') FROM aois;",
        "SELECT dblink('host=evil', 'SELECT 1') FROM aois;",
        "SELECT * FROM pg_catalog.pg_tables;",
        "SELECT * FROM users;",
        "SELECT * FROM audit_logs;",
        "SELECT * INTO leaked_table FROM aois;",
        "SELECT * FROM aois WHERE aoi_id = 'houston_tanks' FOR UPDATE;",
    ]
    for q in bad_queries:
        ok, err = SQLGuard.validate_postgis_sql(q)
        assert not ok, f"SQLGuard unexpectedly allowed: {q}"
        assert err

    # Cross-tenant AOI isolation
    ok_scope, err_scope = SQLGuard.validate_postgis_sql(
        "SELECT id FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks';",
        allowed_aoi_ids={"bengaluru_peenya"},
        required_aoi_id="bengaluru_peenya",
    )
    assert not ok_scope
    assert "Authorization violation" in (err_scope or "") or "Scope violation" in (err_scope or "")


def test_query_planner_zero_detection_and_config_cache():
    """Verify Bug 4 (exact class), Bug 5 (0-feature cache hit), and Bug 6 (config hash invalidation)."""
    planner = QueryPlanner()
    # Force heuristic bypass check by verifying _check_vlm_needed directly
    # 1. Exact zero-detection cache entry exists on bengaluru_peenya 'storage tank'
    req, zeros, hit = planner._check_vlm_needed(
        aoi_id="bengaluru_peenya",
        unmapped_targets=["storage tank"],
        cleaning_mode="python_morph",
    )
    assert req is False
    assert hit is True
    assert "storage tank" in zeros

    # 2. Config change (different box_threshold) MUST invalidate cache cleanly
    req_changed, _, hit_changed = planner._check_vlm_needed(
        aoi_id="houston_tanks",
        unmapped_targets=["storage tank"],
        cleaning_mode="python_morph",
        box_threshold=0.45,
    )
    assert req_changed is True
    assert hit_changed is False

    # 3. Class normalization stays exact (does not match unrelated classes)
    assert normalize_class_label("  Storage   Tanks ") == "storage tank"
    assert normalize_class_label("warehouses") == "warehouse"


def test_scalar_query_preservation_and_single_execution():
    """Verify Bug 3 (scalar/tabular output preserved) and Bug 10 (no EXPLAIN ANALYZE double execution)."""
    fake_llm = MagicMock()
    fake_llm.generate_structured.return_value = QueryPlan(
        raw_query="How many storage tanks are in houston_tanks?",
        aoi_id="houston_tanks",
        known_osm_layers=[],
        unmapped_vlm_targets=["storage tank"],
        spatial_operations=[],
    )
    fake_llm.generate_text.return_value = (
        "SELECT COUNT(*) AS tank_count FROM vlm_extracted_features "
        "WHERE aoi_id = 'houston_tanks' AND class_label = 'storage tank'"
    )

    orch = GeoAgentOrchestrator(
        planner=QueryPlanner(llm_client=fake_llm),
        sql_gen=SQLGenerator(llm_client=fake_llm),
    )
    resp = orch.execute("How many storage tanks are in houston_tanks?", aoi_id="houston_tanks")

    assert resp.row_count == 1
    assert resp.columns == ["tank_count"]
    assert isinstance(resp.scalar_result, int) and resp.scalar_result >= 80
    assert resp.rows[0]["tank_count"] == resp.scalar_result
    assert resp.geojson["features"] == []
    assert resp.explain_analyze is None  # Default avoids EXPLAIN double-execution overhead


def test_association_miner_support_vs_confidence_and_distance():
    """Verify Bug 7 (dynamic distance) & Bug 8 (distinct support vs confidence and counts)."""
    assert _extract_distance_meters("Find tanks within 250m of roads", []) == 250.0
    assert _extract_distance_meters("Find tanks within 1.5 km of waterways", []) == 1500.0

    miner = SpatialAssociationRuleMiner()
    rules = miner.mine_rules("houston_tanks", "storage tank", reference_layers=["osm_waterways"], distance_meters=500.0)
    assert len(rules) >= 1
    dwithin_rule = rules[0]
    assert dwithin_rule.antecedent_count >= 80
    assert dwithin_rule.universe_count > dwithin_rule.antecedent_count
    assert dwithin_rule.support_pct != dwithin_rule.confidence_pct
    assert dwithin_rule.lift > 0.0


def test_per_object_instance_metadata_and_cleanup():
    """Verify Bug 9: PostGISTopologyIngestor attaches distinct per-object scores rather than scalar uniform copies."""
    ingestor = PostGISTopologyIngestor()
    test_label = "__pytest_v2_obj__"
    try:
        records = [
            {"geometry": box(100, 100, 120, 120), "area_sqm": 400.0, "vertex_count": 5, "is_valid": True, "engine_used": "python_morph"},
            {"geometry": box(500, 500, 530, 530), "area_sqm": 900.0, "vertex_count": 5, "is_valid": True, "engine_used": "python_morph"},
        ]
        dets = [
            {"world_bbox": [99, 99, 121, 121], "box": [10, 10, 30, 30], "score": 0.91, "gdino_score": 0.77, "remoteclip_prob": 0.96, "sam_iou": 0.94, "crop_path": "outputs/crops/test_a.png"},
            {"world_bbox": [499, 499, 531, 531], "box": [50, 50, 80, 80], "score": 0.42, "gdino_score": 0.35, "remoteclip_prob": 0.51, "sam_iou": 0.81, "crop_path": "outputs/crops/test_b.png"},
        ]
        res = ingestor.ingest_features(
            aoi_id="bengaluru_peenya",
            class_label=test_label,
            extraction_mode="terrasql_hybrid",
            cleaning_mode="python_morph",
            cleaned_records=records,
            utm_epsg=32643,
            detections_meta=dets,
        )
        assert res["inserted_count"] == 2

        with get_admin_engine().connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT confidence, gdino_score, remoteclip_prob, sam_iou, crop_path "
                    "FROM vlm_extracted_features "
                    "WHERE aoi_id = 'bengaluru_peenya' AND class_label = :lbl "
                    "ORDER BY area_sqm ASC;"
                ),
                {"lbl": test_label},
            ).fetchall()
        assert len(rows) == 2
        assert abs(rows[0].confidence - 0.91) < 1e-4
        assert abs(rows[1].confidence - 0.42) < 1e-4
        assert rows[0].crop_path == "outputs/crops/test_a.png"
        assert rows[1].crop_path == "outputs/crops/test_b.png"
    finally:
        with get_admin_engine().begin() as conn:
            conn.execute(
                text("DELETE FROM vlm_extracted_features WHERE aoi_id = 'bengaluru_peenya' AND class_label = :lbl;"),
                {"lbl": test_label},
            )
            conn.execute(
                text("DELETE FROM extraction_cache_log WHERE aoi_id = 'bengaluru_peenya' AND class_label = :lbl;"),
                {"lbl": test_label},
            )


def test_global_crs_upload_validation_and_zip_slip(tmp_path: Path):
    """Verify dynamic global UTM EPSG calculation, GeoTIFF metadata check, and Zip-Slip defense."""
    assert get_utm_epsg(77.515, 13.028) == 32643  # Bengaluru
    assert get_utm_epsg(-95.10, 29.72) == 32615   # Houston
    assert get_utm_epsg(151.209, -33.868) == 32756  # Sydney South Hemisphere

    _, area_km = validate_aoi_bbox([-95.10, 29.72, -95.09, 29.73])
    assert 0.5 < area_km < 5.0
    with pytest.raises(UploadValidationError):
        validate_aoi_bbox([-96.0, 29.0, -94.0, 31.0])  # Exceeds 100 sq km limit

    # GeoTIFF upload check using Bengaluru EPSG:32643 synthetic raster
    tif_path = tmp_path / "bengaluru_tile.tif"
    arr = np.zeros((3, 64, 64), dtype=np.uint8)
    with rasterio.open(
        tif_path,
        "w",
        driver="GTiff",
        height=64,
        width=64,
        count=3,
        dtype=rasterio.uint8,
        crs="EPSG:32643",
        transform=from_origin(772500.0, 1442000.0, 0.5, 0.5),
    ) as dst:
        dst.write(arr)
    meta = validate_geotiff_upload(tif_path)
    assert meta["epsg"] == 32643
    assert meta["is_multispectral"] is False
    assert meta["band_count"] == 3

    # Zip-slip defense
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../escaped.txt", "pwned")
    with pytest.raises(UploadValidationError):
        safe_extract_zip(bad_zip, tmp_path / "out")


def test_portable_grass_resolution_and_fallback_labeling(tmp_path: Path):
    """Verify portable GRASS lookup and strict fallback engine labeling (never claims Python is GRASS)."""
    grass_path = resolve_grass_bin("auto")
    if grass_path:
        assert Path(grass_path).exists()

    cleaner = GrassTopologyCleaner(grass_bin="nonexistent_grass_binary_12345")
    dummy_tif = tmp_path / "mask.tif"
    mask = np.zeros((32, 32), dtype=np.uint8)
    mask[8:16, 8:16] = 255
    with rasterio.open(
        dummy_tif,
        "w",
        driver="GTiff",
        height=32,
        width=32,
        count=1,
        dtype=rasterio.uint8,
        crs="EPSG:32643",
        transform=from_origin(772500.0, 1442000.0, 1.0, 1.0),
    ) as dst:
        dst.write(mask, 1)

    recs = cleaner.clean_mask_geotiff(dummy_tif, tmp_path / "out.gpkg", utm_epsg=32643)
    assert cleaner.last_engine_used == "python_morph_fallback"
    assert cleaner.last_fallback_reason is not None
    assert len(recs) == 1
    assert recs[0]["engine_used"] == "python_morph_fallback"


def test_gpu_lock_and_v2_health_endpoints():
    """Verify GPU mutual exclusion lock and TerraSQL 2.0 health/config endpoints."""
    with acquire_gpu_lock(holder_id="pytest_lock_check") as lock_meta:
        status_during = get_gpu_lock_status()
        assert status_during["locked"] is True
        assert status_during["holder"] == "pytest_lock_check"
        assert "token" in lock_meta

    status_after = get_gpu_lock_status()
    assert status_after["locked"] is False

    h = client.get("/api/v2/health")
    assert h.status_code == 200
    assert h.json()["status"] == "healthy"
    assert h.json()["version"] == "2.0.0"

    cfg = client.get("/api/v2/system/config")
    assert cfg.status_code == 200
    assert "max_upload_mb" in cfg.json()
    assert "LLM_API_KEY" not in json.dumps(cfg.json())
