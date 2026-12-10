from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.main import app
from src.config import settings

client = TestClient(app)


def _register_or_login(username: str, email: str, password: str) -> str:
    reg = client.post(
        "/api/v2/auth/register",
        json={"username": username, "email": email, "password": password},
    )
    if reg.status_code == 201:
        return reg.json()["access_token"]
    login = client.post(
        "/api/v2/auth/login",
        json={"identifier": username, "password": password},
    )
    assert login.status_code == 200, login.text
    return login.json()["access_token"]


def test_analytics_endpoint_returns_real_postgis_distributions() -> None:
    res = client.get("/api/v2/analytics/houston_tanks")
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["aoi"]["aoi_id"] == "houston_tanks"
    assert body["aoi"]["total_vlm_features"] >= 80
    assert len(body["by_category"]) >= 1
    assert len(body["confidence_histogram"]) == 4
    assert len(body["waterway_distance_histogram"]) == 4
    assert len(body["scatter_features"]) >= 80
    assert any(c["aoi_id"] == "houston_tanks" for c in body["aoi_comparisons"])
    assert "redis_connected" in body["gpu_telemetry"]
    assert "gpu" in body["gpu_telemetry"]


def test_exports_all_seven_formats_and_selected_ids() -> None:
    analytics = client.get("/api/v2/analytics/houston_tanks").json()
    sample_ids = [str(f["id"]) for f in analytics["scatter_features"][:3]]
    ids_param = ",".join(sample_ids)

    # 1. GeoJSON with selected IDs filter
    gj = client.get(f"/api/v2/exports/houston_tanks?format=geojson&layer=vlm_extracted_features&feature_ids={ids_param}")
    assert gj.status_code == 200, gj.text
    gj_json = gj.json()
    assert len(gj_json["features"]) == 3

    # 2. GeoPackage (multi-layer)
    gpkg = client.get("/api/v2/exports/houston_tanks?format=gpkg&layer=all")
    assert gpkg.status_code == 200, gpkg.text
    assert gpkg.content[:15] == b"SQLite format 3"

    # 3. Zipped Shapefile
    shp = client.get("/api/v2/exports/houston_tanks?format=shapefile&layer=vlm_extracted_features")
    assert shp.status_code == 200, shp.text
    with zipfile.ZipFile(io.BytesIO(shp.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith(".shp") for n in names)
        assert any(n.endswith(".dbf") for n in names)

    # 4. KML
    kml = client.get("/api/v2/exports/houston_tanks?format=kml&layer=vlm_extracted_features")
    assert kml.status_code == 200, kml.text
    assert b"<kml" in kml.content or b"<?xml" in kml.content

    # 5. CSV
    csv_res = client.get(f"/api/v2/exports/houston_tanks?format=csv&layer=vlm_extracted_features&feature_ids={ids_param}")
    assert csv_res.status_code == 200, csv_res.text
    assert len(csv_res.text.strip().splitlines()) == 4  # header + 3 selected rows

    # 6. Excel (.xlsx)
    xlsx = client.get("/api/v2/exports/houston_tanks?format=xlsx&layer=vlm_extracted_features")
    assert xlsx.status_code == 200, xlsx.text
    assert xlsx.content[:2] == b"PK"

    # 7. GeoTIFF source imagery
    tif = client.get("/api/v2/exports/houston_tanks?format=geotiff")
    assert tif.status_code == 200, tif.text
    assert tif.content[:4] in (b"II*\x00", b"MM\x00*")


def test_pdf_and_html_scientific_report_generation() -> None:
    before = set(Path(settings.REPORTS_DIR).glob("houston_tanks_*")) if Path(settings.REPORTS_DIR).exists() else set()
    try:
        pdf_res = client.post(
            "/api/v2/reports/generate",
            json={
                "aoi_id": "houston_tanks",
                "format": "pdf",
                "project_title": "Pytest Verified Houston Report",
            },
        )
        assert pdf_res.status_code == 200, pdf_res.text
        assert pdf_res.content[:4] == b"%PDF"

        html_res = client.post(
            "/api/v2/reports/generate",
            json={
                "aoi_id": "houston_tanks",
                "format": "html",
                "project_title": "Pytest Verified Houston HTML",
            },
        )
        assert html_res.status_code == 200, html_res.text
        assert "Pytest Verified Houston HTML" in html_res.text
        assert "houston_tanks" in html_res.text
    finally:
        if Path(settings.REPORTS_DIR).exists():
            after = set(Path(settings.REPORTS_DIR).glob("houston_tanks_*"))
            for created in after - before:
                created.unlink(missing_ok=True)


def test_saved_queries_and_annotations_crud() -> None:
    from sqlalchemy import text
    from db.connection import get_admin_engine

    token = _register_or_login("pytest_phase9_user", "pytest_phase9@terrasql.local", "TerraSQL!2026_Test")
    headers = {"Authorization": f"Bearer {token}"}

    sq_id = None
    ann_id = None
    priv_proj_id = None
    priv_aoi_id = "pytest_p9_ann_aoi"
    try:
        # 1. Saved queries work for any viewer of accessible demo AOIs
        cr_sq = client.post(
            "/api/v2/saved-queries",
            headers=headers,
            json={
                "aoi_id": "houston_tanks",
                "project_id": "proj_terrasql_demo",
                "title": "Tanks Near Ship Channel",
                "prompt": "Find storage tanks within 500m of waterways",
                "generated_sql": "SELECT id FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks';",
            },
        )
        assert cr_sq.status_code == 201, cr_sq.text
        sq_id = cr_sq.json()["saved_query"]["id"]

        listed_sq = client.get("/api/v2/saved-queries?aoi_id=houston_tanks", headers=headers)
        assert listed_sq.status_code == 200
        assert any(q["id"] == sq_id for q in listed_sq.json()["saved_queries"])

        # 2. Non-editor annotating public demo project is strictly blocked (403)
        denied_ann = client.post(
            "/api/v2/annotations",
            headers=headers,
            json={
                "aoi_id": "houston_tanks",
                "project_id": "proj_terrasql_demo",
                "title": "Unauthorized Demo Write",
                "notes": "Should fail with 403",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [-95.105, 29.718],
                        [-95.100, 29.718],
                        [-95.100, 29.722],
                        [-95.105, 29.722],
                        [-95.105, 29.718],
                    ]],
                },
            },
        )
        assert denied_ann.status_code == 403

        # 3. Owner creates private project + private AOI, then creates, lists, and deletes annotation
        pr = client.post(
            "/api/v2/projects",
            headers=headers,
            json={"name": "Pytest Phase9 Private Workspace", "description": "Annotation CRUD verification"},
        )
        assert pr.status_code == 201, pr.text
        priv_proj_id = pr.json()["project"]["id"]

        aoi_res = client.post(
            "/api/v2/aois",
            headers=headers,
            json={
                "aoi_id": priv_aoi_id,
                "name": "Pytest Private Annotation AOI",
                "project_id": priv_proj_id,
                "bbox": [-95.106, 29.717, -95.099, 29.723],
                "imagery_source": "osm_only",
                "ingest_osm": False,
            },
        )
        assert aoi_res.status_code in (201, 202), aoi_res.text

        cr_ann = client.post(
            "/api/v2/annotations",
            headers=headers,
            json={
                "aoi_id": priv_aoi_id,
                "project_id": priv_proj_id,
                "title": "Pytest Inspection Note",
                "notes": "Verify tank perimeter",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [-95.105, 29.718],
                        [-95.100, 29.718],
                        [-95.100, 29.722],
                        [-95.105, 29.722],
                        [-95.105, 29.718],
                    ]],
                },
            },
        )
        assert cr_ann.status_code == 201, cr_ann.text
        ann_id = cr_ann.json()["annotation"]["id"]

        listed_ann = client.get(f"/api/v2/annotations?aoi_id={priv_aoi_id}", headers=headers)
        assert listed_ann.status_code == 200
        assert any(a["id"] == ann_id for a in listed_ann.json()["annotations"])
    finally:
        if sq_id:
            client.delete(f"/api/v2/saved-queries/{sq_id}", headers=headers)
        if ann_id:
            client.delete(f"/api/v2/annotations/{ann_id}", headers=headers)
        for d in (
            Path("data/uploads") / priv_aoi_id,
            Path("data/aois") / priv_aoi_id,
            Path("outputs") / priv_aoi_id,
        ):
            shutil.rmtree(d, ignore_errors=True)
        eng = get_admin_engine()
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM jobs WHERE aoi_id = :aoi;"), {"aoi": priv_aoi_id})
            conn.execute(text("DELETE FROM aois WHERE aoi_id = :aoi;"), {"aoi": priv_aoi_id})
            if priv_proj_id:
                conn.execute(text("DELETE FROM audit_logs WHERE project_id = :pid;"), {"pid": priv_proj_id})
                conn.execute(text("DELETE FROM projects WHERE id = :pid;"), {"pid": priv_proj_id})
            row_u = conn.execute(text("SELECT id FROM users WHERE username = 'pytest_phase9_user';")).fetchone()
            if row_u:
                conn.execute(text("DELETE FROM saved_queries WHERE user_id = :uid;"), {"uid": row_u.id})
                conn.execute(text("DELETE FROM audit_logs WHERE user_id = :uid;"), {"uid": row_u.id})
                conn.execute(text("DELETE FROM projects WHERE owner_id = :uid;"), {"uid": row_u.id})
                conn.execute(text("DELETE FROM users WHERE id = :uid;"), {"uid": row_u.id})
