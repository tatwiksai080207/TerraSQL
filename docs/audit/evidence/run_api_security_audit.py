from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from db.connection import get_admin_engine, get_readonly_engine
from src.agent.sql_guard import SQLGuard
from src.api.main import app

client = TestClient(app, raise_server_exceptions=False)


def run_api_and_security_audit() -> Dict[str, Any]:
    # 1. Enumerate every OpenAPI path + method + also include /api/v2/crops
    spec = app.openapi()
    paths = spec.get("paths", {})
    print(f"OpenAPI paths enumerated: {len(paths)}")

    # Probe endpoints systematically (read/anon/invalid/security tests)
    results: List[Dict[str, Any]] = []

    def record(method: str, route: str, test_desc: str, status_code: int, ok: bool, detail: str = "") -> None:
        results.append({
            "method": method,
            "route": route,
            "test": test_desc,
            "status_code": status_code,
            "ok": ok,
            "detail": detail[:220],
        })

    # Setup 2 isolated test users
    u1_resp = client.post("/api/v2/auth/register", json={"email": "audit_u1@terrasql.local", "username": "audit_u1", "password": "AuditPass!123"})
    if u1_resp.status_code == 409:
        u1_resp = client.post("/api/v2/auth/login", json={"identifier": "audit_u1", "password": "AuditPass!123"})
    u2_resp = client.post("/api/v2/auth/register", json={"email": "audit_u2@terrasql.local", "username": "audit_u2", "password": "AuditPass!456"})
    if u2_resp.status_code == 409:
        u2_resp = client.post("/api/v2/auth/login", json={"identifier": "audit_u2", "password": "AuditPass!456"})

    t1 = u1_resp.json()["access_token"]
    t2 = u2_resp.json()["access_token"]
    u1_id = u1_resp.json()["user"]["id"]
    u2_id = u2_resp.json()["user"]["id"]
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    u1_proj = None
    u1_aoi = "audit_priv_u1_aoi"

    try:
        # Create private project + AOI for U1
        p1 = client.post("/api/v2/projects", headers=h1, json={"name": "Audit Private U1", "description": "Isolation check"})
        u1_proj = p1.json()["project"]["id"]
        client.post("/api/v2/aois", headers=h1, json={
            "aoi_id": u1_aoi, "name": "Audit U1 AOI", "project_id": u1_proj,
            "bbox": [-95.106, 29.717, -95.099, 29.723], "imagery_source": "osm_only", "ingest_osm": False,
        })

        # --- SECURITY EXPLOIT VERIFICATION ---
        # Exploit A: POST /api/v2/imagery/{aoi}/fetch-scene without auth (P1)
        ex_a = client.post("/api/v2/imagery/houston_tanks/fetch-scene", json={"collection": "sentinel-2-l2a", "max_cloud_cover": 20})
        record("POST", "/api/v2/imagery/{aoi_id}/fetch-scene", "Anon write check (should be 401)", ex_a.status_code, ex_a.status_code == 401, ex_a.text)

        # Exploit B: SQLGuard OR 1=1 & UNION SELECT tenant bypass (P1)
        ok_or, err_or = SQLGuard.validate_postgis_sql(
            f"SELECT id, aoi_id FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' OR 1=1",
            allowed_aoi_ids={"houston_tanks"}, required_aoi_id="houston_tanks",
        )
        record("AST", "SQLGuard.OR_1_eq_1", "Blocks OR 1=1 tenant bypass (should be False)", 0 if not ok_or else 200, not ok_or, str(err_or or "BYPASSED!"))

        ok_union, err_union = SQLGuard.validate_postgis_sql(
            f"SELECT id FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks' UNION SELECT id FROM vlm_extracted_features",
            allowed_aoi_ids={"houston_tanks"}, required_aoi_id="houston_tanks",
        )
        record("AST", "SQLGuard.UNION_unfiltered", "Blocks UNION second branch without aoi_id (should be False)", 0 if not ok_union else 200, not ok_union, str(err_union or "BYPASSED!"))

        ok_nested, err_nested = SQLGuard.validate_postgis_sql(
            "SELECT ST_Area(ST_Transform(geom_4326, 3857)) FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks'",
            allowed_aoi_ids={"houston_tanks"}, required_aoi_id="houston_tanks",
        )
        record("AST", "SQLGuard.nested_4326", "Detects geom_4326 inside ST_Area(ST_Transform(...))", 0 if not ok_nested else 200, not ok_nested, str(err_nested or "BYPASSED!"))

        # Exploit C: Anonymous POST /api/v2/bookmarks (P2)
        ex_bm = client.post("/api/v2/bookmarks", json={"name": "audit_anon_bm", "aoi_id": "houston_tanks", "lon": -95.1, "lat": 29.7, "height_m": 2000})
        record("POST", "/api/v2/bookmarks", "Anon bookmark creation (should be 401)", ex_bm.status_code, ex_bm.status_code == 401, ex_bm.text)
        if ex_bm.status_code in (200, 201):
            bm_id = ex_bm.json().get("bookmark", {}).get("id")
            if bm_id:
                client.delete(f"/api/v2/bookmarks/{bm_id}")

        # Exploit D: Public PII leak in GET /api/v2/projects/proj_terrasql_demo (P2)
        ex_pii = client.get("/api/v2/projects/proj_terrasql_demo")
        members_list = ex_pii.json().get("members", []) if ex_pii.status_code == 200 else []
        leaks_email = any("email" in m for m in members_list)
        record("GET", "/api/v2/projects/{project_id}", "Public demo hides member emails (should be False)", ex_pii.status_code, not leaks_email, f"members={members_list}")

        # Exploit E: U2 cross-tenant read/write attempts against U1 private AOI/project
        c_aoi = client.get(f"/api/v2/aois/{u1_aoi}/status", headers=h2)
        record("GET", "/api/v2/aois/{aoi_id}/status", "Cross-user U2 blocked on U1 AOI (403)", c_aoi.status_code, c_aoi.status_code == 403, c_aoi.text)

        c_lyr = client.get(f"/api/v2/layers/{u1_aoi}", headers=h2)
        record("GET", "/api/v2/layers/{aoi_id}", "Cross-user U2 blocked on U1 layers (403)", c_lyr.status_code, c_lyr.status_code == 403, c_lyr.text)

        c_ana = client.get(f"/api/v2/analytics/{u1_aoi}", headers=h2)
        record("GET", "/api/v2/analytics/{aoi_id}", "Cross-user U2 blocked on U1 analytics (403)", c_ana.status_code, c_ana.status_code == 403, c_ana.text)

        c_exp = client.get(f"/api/v2/exports/{u1_aoi}?format=geojson", headers=h2)
        record("GET", "/api/v2/exports/{aoi_id}", "Cross-user U2 blocked on U1 export (403)", c_exp.status_code, c_exp.status_code == 403, c_exp.text)

        c_fly = client.post("/api/v2/chat", headers=h2, json={
            "aoi_id": "houston_tanks", "message": "fly",
            "confirmed_tool": {"tool_name": "fly_to_location", "tool_args": {"aoi_id": u1_aoi}},
        })
        fly_status = c_fly.json().get("tool_result", {}).get("status") if c_fly.status_code == 200 else c_fly.status_code
        record("POST", "/api/v2/chat", "Blocks confirmed_tool fly_to_location targeting private U1 AOI", c_fly.status_code, fly_status in ("error", 403) or c_fly.status_code == 403, c_fly.text)

        # Exploit F: PostgreSQL role isolation checks on terrasql_reader
        ro = get_readonly_engine()
        with ro.connect() as rc:
            for tbl in ("users", "projects", "project_members", "audit_logs", "conversations", "messages"):
                try:
                    rc.execute(text(f"SELECT count(*) FROM {tbl};")).scalar()
                    record("SQL", f"terrasql_reader SELECT {tbl}", "Denied privilege", 200, False, "ALLOWED SELECT!")
                except Exception as exc:
                    rc.rollback()
                    record("SQL", f"terrasql_reader SELECT {tbl}", "Denied privilege", 403, True, str(exc).splitlines()[0])

        # Exploit G: Encrypted ZIP / zip-slip / corrupt GeoTIFF upload checks
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("../../evil.shp", b"bad")
        zbuf.seek(0)
        ex_zip = client.post(f"/api/v2/aois/{u1_aoi}/upload/vector", headers=h1, data={"layer_name": "evil"}, files={"file": ("evil.zip", zbuf, "application/zip")})
        record("POST", "/api/v2/aois/{aoi_id}/upload/vector", "Blocks zip-slip traversal with 400", ex_zip.status_code, ex_zip.status_code == 400, ex_zip.text)

        # Exploit H: 500 error triggers spotted in audit
        ex_v = client.post("/api/v2/analysis/run", headers=h1, json={"aoi_id": "houston_tanks", "operation": "viewshed", "source_layer": "vlm_extracted_features", "params": {}})
        record("POST", "/api/v2/analysis/run", "Viewshed missing params returns clean 400/422 (not 500)", ex_v.status_code, ex_v.status_code in (400, 422), ex_v.text[:150])

        ex_bbox = client.get("/api/v2/layers/houston_tanks/features?layer=vlm_extracted_features&bbox=abc,1,2,3")
        record("GET", "/api/v2/layers/{aoi_id}/features", "Invalid bbox returns clean 400/422 (not 500)", ex_bbox.status_code, ex_bbox.status_code in (400, 422), ex_bbox.text[:150])

        # Exploit I: Encrypted ZIP upload returns clean 400 (not 500)
        z_corrupt = io.BytesIO(b"not a zip at all")
        ex_bad_zip = client.post(f"/api/v2/aois/{u1_aoi}/upload/vector", headers=h1, data={"layer_name": "corrupt"}, files={"file": ("corrupt.zip", z_corrupt, "application/zip")})
        record("POST", "/api/v2/aois/{aoi_id}/upload/vector", "Corrupt ZIP returns clean 400 (not 500)", ex_bad_zip.status_code, ex_bad_zip.status_code == 400, ex_bad_zip.text[:150])

        # Exploit J: Corrupt GeoTIFF upload returns clean 400 (not 500)
        ex_bad_tif = client.post(f"/api/v2/aois/{u1_aoi}/upload/geotiff", headers=h1, files={"file": ("bad.tif", io.BytesIO(b"not_tiff"), "image/tiff")})
        record("POST", "/api/v2/aois/{aoi_id}/upload/geotiff", "Corrupt GeoTIFF returns clean 400 (not 500)", ex_bad_tif.status_code, ex_bad_tif.status_code == 400, ex_bad_tif.text[:150])

        # Exploit K: Anonymous read/delete on conversations
        ex_conv_list = client.get("/api/v2/conversations?aoi_id=houston_tanks")
        has_anon_conv = any(True for _ in (ex_conv_list.json().get("conversations") or [])) if ex_conv_list.status_code == 200 else False
        record("GET", "/api/v2/conversations", "Anonymous user isolated from prior anon threads", ex_conv_list.status_code, not has_anon_conv, f"returned {len(ex_conv_list.json().get('conversations', []))} anon threads")

        # Exploit L: Tiles invalid bands / out-of-bounds PNG header check
        tile_oob = client.get("/api/v2/tiles/img_houston_tanks_primary/16/0/0.png")
        is_valid_png_oob = tile_oob.status_code == 200 and tile_oob.content[:8] == b"\x89PNG\r\n\x1a\n"
        record("GET", "/api/v2/tiles/{imagery_id}/{z}/{x}/{y}.png", "OOB tile returns valid decodable PNG", tile_oob.status_code, is_valid_png_oob)

        tile_bad_band = client.get("/api/v2/tiles/img_houston_tanks_primary/preview.png?bands=99")
        record("GET", "/api/v2/tiles/{imagery_id}/preview.png", "Out-of-range band returns 400/422 (not 500)", tile_bad_band.status_code, tile_bad_band.status_code in (400, 422), tile_bad_band.text[:150])

        # Core positive endpoint sweeps
        for route in ["/health", "/api/v2/health", "/api/v2/system/config", "/api/aois", "/api/v2/projects", "/api/v2/analysis/catalog", "/api/v2/layers/houston_tanks", "/api/v2/analytics/houston_tanks", "/api/v2/imagery/houston_tanks", "/api/v2/detection/cache/houston_tanks", "/api/v2/features/houston_tanks", "/api/v2/jobs"]:
            r = client.get(route)
            record("GET", route, "Healthy 200 response", r.status_code, r.status_code == 200)

    finally:
        # Clean up isolated audit users/AOI/project/logs completely
        eng = get_admin_engine()
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :aoi;"), {"aoi": u1_aoi})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :aoi;"), {"aoi": u1_aoi})
            conn.execute(text("DELETE FROM audit_logs WHERE user_id IN (:u1, :u2) OR aoi_id = :aoi OR detail LIKE '%audit_%';"), {"u1": u1_id, "u2": u2_id, "aoi": u1_aoi})
            conn.execute(text("DELETE FROM project_members WHERE user_id IN (:u1, :u2);"), {"u1": u1_id, "u2": u2_id})
            conn.execute(text("DELETE FROM projects WHERE owner_id IN (:u1, :u2);"), {"u1": u1_id, "u2": u2_id})
            conn.execute(text("DELETE FROM users WHERE id IN (:u1, :u2);"), {"u1": u1_id, "u2": u2_id})

    summary = {
        "openapi_paths": len(paths),
        "checks_total": len(results),
        "passed": sum(1 for r in results if r["ok"]),
        "failed": sum(1 for r in results if not r["ok"]),
        "results": results,
    }
    Path("docs/audit/evidence/api_security_audit.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"API & Security Audit Summary: {summary['passed']}/{summary['checks_total']} passed, {summary['failed']} failed")
    for r in results:
        if not r["ok"]:
            print(f"  [FAIL] {r['method']} {r['route']} - {r['test']} (status={r['status_code']}): {r['detail']}")
    return summary


if __name__ == "__main__":
    run_api_and_security_audit()
