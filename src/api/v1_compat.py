from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import geopandas as gpd
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from shapely.geometry import box
from sqlalchemy import text
from starlette.background import BackgroundTask

from db.connection import get_admin_engine, get_readonly_engine
from src.agent.orchestrator import GeoAgentOrchestrator
from src.agent.schemas import PipelineResponse
from src.auth.dependencies import (
    AuthenticatedUser,
    can_write_aoi,
    check_aoi_access,
    get_accessible_aoi_ids,
    get_current_user,
    get_optional_user,
    require_project_access,
)
from src.ingestion.crs_utils import get_utm_epsg
from src.ingestion.validators import UploadValidationError, validate_aoi_bbox

router = APIRouter(tags=["TerraSQL v1 Compatibility"])


class CreateAOIRequest(BaseModel):
    aoi_id: str = Field(pattern="^[a-zA-Z0-9_-]{3,64}$", description="Unique identifier for the study area")
    name: str = Field(min_length=1, max_length=160, description="Descriptive title of the AOI")
    bbox: List[float] = Field(description="[west, south, east, north] in EPSG:4326")
    utm_epsg: Optional[int] = Field(default=None, description="Projected metric EPSG code (computed if None)")
    project_id: Optional[str] = Field(default="proj_terrasql_demo", description="Parent project ID")


class QueryRequest(BaseModel):
    query: str = Field(description="Natural language spatial question")
    aoi_id: str = Field(description="Target study area identifier")
    cleaning_mode: Optional[str] = Field(default="python_morph", description="'python_morph' or 'grass'")


@router.get("/health")
def health_check() -> Dict[str, str]:
    """Health check endpoint."""
    return {"status": "healthy", "service": "terrasql_api", "version": "2.0.0"}


@router.get("/api/aois")
def list_aois(user: Optional[AuthenticatedUser] = Depends(get_optional_user)) -> List[Dict[str, Any]]:
    """List registered Areas of Interest accessible to the active user/session with metadata and layer counts."""
    accessible = get_accessible_aoi_ids(user)
    if not accessible:
        return []

    engine = get_readonly_engine()
    results = []
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT a.aoi_id, a.name, a.utm_epsg, a.gsd_meters, a.status, a.project_id,
                       ST_AsGeoJSON(a.bbox_4326) AS bounds_geojson,
                       (SELECT count(*) FROM osm_waterways w WHERE w.aoi_id = a.aoi_id) AS waterways_count,
                       (SELECT count(*) FROM osm_roads r WHERE r.aoi_id = a.aoi_id) AS roads_count,
                       (SELECT count(*) FROM osm_buildings b WHERE b.aoi_id = a.aoi_id) AS buildings_count,
                       (SELECT count(*) FROM vlm_extracted_features v WHERE v.aoi_id = a.aoi_id) AS vlm_features_count
                FROM aois a
                ORDER BY a.aoi_id;
                """
            )
        ).fetchall()

        for r in rows:
            if r.aoi_id not in accessible:
                continue
            bounds = None
            if r.bounds_geojson:
                try:
                    bounds = json.loads(r.bounds_geojson)
                except Exception:
                    pass
            results.append(
                {
                    "aoi_id": r.aoi_id,
                    "name": r.name,
                    "utm_epsg": r.utm_epsg,
                    "gsd_meters": r.gsd_meters,
                    "status": r.status or "ready",
                    "project_id": r.project_id,
                    "bounds_geojson": bounds,
                    "counts": {
                        "waterways": r.waterways_count,
                        "roads": r.roads_count,
                        "buildings": r.buildings_count,
                        "vlm_features": r.vlm_features_count,
                    },
                }
            )
    return results


@router.post("/api/aois/create")
def create_aoi(
    payload: CreateAOIRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Register a study area footprint in PostGIS with bbox validation and dynamic UTM calculation."""
    try:
        (west, south, east, north), area_sqkm = validate_aoi_bbox(payload.bbox)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    utm_code = payload.utm_epsg or get_utm_epsg((west + east) / 2.0, (south + north) / 2.0)
    if utm_code not in range(32601, 32661) and utm_code not in range(32701, 32761):
        raise HTTPException(status_code=400, detail="utm_epsg must identify a WGS84 UTM zone.")
    project_id = payload.project_id or "proj_terrasql_demo"
    require_project_access(project_id, user, min_permission="editor")
    poly_4326 = box(west, south, east, north)
    wkt_4326 = poly_4326.wkt

    engine = get_admin_engine()
    with engine.begin() as conn:
        inserted = conn.execute(
            text(
                """
                INSERT INTO aois (aoi_id, name, source_type, raster_path, gsd_meters, utm_epsg,
                                  project_id, owner_id, status, bbox_utm, bbox_4326)
                VALUES (
                    :aoi_id, :name, 'custom_api', '', 0.6, :utm_epsg,
                    :project_id, :owner_id, 'ready',
                    ST_SetSRID(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :utm_epsg), 0),
                    ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326)
                )
                ON CONFLICT (aoi_id) DO NOTHING
                RETURNING aoi_id;
                """
            ),
            {
                "aoi_id": payload.aoi_id,
                "name": payload.name,
                "utm_epsg": utm_code,
                "project_id": project_id,
                "owner_id": user.id,
                "wkt": wkt_4326,
            },
        ).scalar()
        if inserted is None:
            raise HTTPException(status_code=409, detail=f"AOI '{payload.aoi_id}' already exists.")

    return {
        "status": "success",
        "message": f"AOI '{payload.aoi_id}' registered successfully.",
        "utm_epsg": utm_code,
        "area_sqkm": area_sqkm,
    }


@router.post("/api/query", response_model=PipelineResponse)
def execute_query(
    payload: QueryRequest,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> PipelineResponse:
    """Execute neuro-symbolic natural language spatial query with AOI scope enforcement."""
    check_aoi_access(payload.aoi_id, user, require_write=False)
    accessible = get_accessible_aoi_ids(user)
    orchestrator = GeoAgentOrchestrator()
    return orchestrator.execute(
        user_query=payload.query,
        aoi_id=payload.aoi_id,
        cleaning_mode=payload.cleaning_mode or "python_morph",
        allowed_aoi_ids=accessible,
        allow_extraction=can_write_aoi(payload.aoi_id, user),
    )


@router.get("/api/export/gpkg/{aoi_id}")
def export_geopackage(
    aoi_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> FileResponse:
    """Export all AOI layers into a single QGIS-ready GeoPackage."""
    check_aoi_access(aoi_id, user, require_write=False)
    engine = get_readonly_engine()
    temp_dir = tempfile.TemporaryDirectory(prefix="terrasql-gpkg-")
    gpkg_path = Path(temp_dir.name) / "export.gpkg"
    try:
        with engine.connect() as conn:
            layers_written = _write_geopackage(conn, aoi_id, gpkg_path)
        if not layers_written:
            raise HTTPException(status_code=404, detail=f"No geographic layers found for AOI '{aoi_id}'.")
    except Exception:
        temp_dir.cleanup()
        raise

    return FileResponse(
        path=str(gpkg_path),
        filename=f"{aoi_id}_terrasql.gpkg",
        media_type="application/geopackage+sqlite3",
        background=BackgroundTask(temp_dir.cleanup),
    )


def _write_geopackage(conn, aoi_id: str, gpkg_path: Path) -> int:
    layers_written = 0
    queries = [
        ("aoi_boundary", "SELECT aoi_id, name, utm_epsg, bbox_4326 AS geometry FROM aois WHERE aoi_id = :aoi"),
        ("osm_waterways", "SELECT id, aoi_id, name, waterway_type, geom_4326 AS geometry FROM osm_waterways WHERE aoi_id = :aoi"),
        ("osm_roads", "SELECT id, aoi_id, name, highway_type, geom_4326 AS geometry FROM osm_roads WHERE aoi_id = :aoi"),
        ("osm_buildings", "SELECT id, aoi_id, name, building_type, area_sqm, geom_4326 AS geometry FROM osm_buildings WHERE aoi_id = :aoi"),
        ("vlm_extracted_features", "SELECT id, aoi_id, class_label, cleaning_mode, confidence, remoteclip_prob, gdino_score, area_sqm, vertex_count, geom_4326 AS geometry FROM vlm_extracted_features WHERE aoi_id = :aoi"),
    ]
    for layer_name, sql_str in queries:
        gdf = gpd.read_postgis(text(sql_str), conn, params={"aoi": aoi_id}, geom_col="geometry", crs="EPSG:4326")
        if not gdf.empty:
            gdf.to_file(gpkg_path, layer=layer_name, driver="GPKG")
            layers_written += 1
    return layers_written
