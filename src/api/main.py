from __future__ import annotations
import json
import tempfile
from pathlib import Path
from typing import List, Dict, Any, Optional

import geopandas as gpd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from shapely.geometry import box, shape

from db.connection import get_admin_engine, get_readonly_engine
from src.ingestion.crs_utils import get_utm_epsg
from src.agent.schemas import PipelineResponse
from src.agent.orchestrator import GeoAgentOrchestrator

app = FastAPI(
    title="TerraSQL GeoAI API",
    description="Open Vocabulary Vision-Language Segmentation and Automated Spatial Querying in PostGIS",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateAOIRequest(BaseModel):
    aoi_id: str = Field(description="Unique identifier for the study area, e.g. 'houston_tanks'")
    name: str = Field(description="Descriptive title of the AOI")
    bbox: List[float] = Field(description="[west, south, east, north] in EPSG:4326")
    utm_epsg: Optional[int] = Field(default=None, description="Projected metric EPSG code (computed if None)")


class QueryRequest(BaseModel):
    query: str = Field(description="Natural language spatial question")
    aoi_id: str = Field(description="Target study area identifier")
    cleaning_mode: Optional[str] = Field(default="python_morph", description="'python_morph' or 'grass'")


@app.get("/health")
def health_check() -> Dict[str, str]:
    """Health check endpoint."""
    return {"status": "healthy", "service": "terrasql_api"}


@app.get("/api/aois")
def list_aois() -> List[Dict[str, Any]]:
    """List all registered Areas of Interest with metadata and layer counts."""
    engine = get_readonly_engine()
    results = []
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT a.aoi_id, a.name, a.utm_epsg, a.gsd_meters,
                       ST_AsGeoJSON(a.bbox_4326) AS bounds_geojson,
                       (SELECT count(*) FROM osm_waterways w WHERE w.aoi_id = a.aoi_id) AS waterways_count,
                       (SELECT count(*) FROM osm_roads r WHERE r.aoi_id = a.aoi_id) AS roads_count,
                       (SELECT count(*) FROM osm_buildings b WHERE b.aoi_id = a.aoi_id) AS buildings_count,
                       (SELECT count(*) FROM vlm_extracted_features v WHERE v.aoi_id = a.aoi_id) AS vlm_features_count
                FROM aois a
                ORDER BY a.aoi_id;
            """)
        ).fetchall()

        for r in rows:
            bounds = None
            if r.bounds_geojson:
                try:
                    bounds = json.loads(r.bounds_geojson)
                except Exception:
                    pass
            results.append({
                "aoi_id": r.aoi_id,
                "name": r.name,
                "utm_epsg": r.utm_epsg,
                "gsd_meters": r.gsd_meters,
                "bounds_geojson": bounds,
                "counts": {
                    "waterways": r.waterways_count,
                    "roads": r.roads_count,
                    "buildings": r.buildings_count,
                    "vlm_features": r.vlm_features_count,
                },
            })
    return results


@app.post("/api/aois/create")
def create_aoi(payload: CreateAOIRequest) -> Dict[str, Any]:
    """Register a new study area footprint in PostGIS."""
    west, south, east, north = payload.bbox
    utm_code = payload.utm_epsg or get_utm_epsg((west + east) / 2.0, (south + north) / 2.0)
    poly_4326 = box(west, south, east, north)
    wkt_4326 = poly_4326.wkt

    engine = get_admin_engine()
    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO aois (aoi_id, name, source_type, raster_path, gsd_meters, utm_epsg, bbox_utm, bbox_4326)
                VALUES (
                    :aoi_id, :name, 'custom_api', '', 0.6, :utm_epsg,
                    ST_SetSRID(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :utm_epsg), 0),
                    ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326)
                )
                ON CONFLICT (aoi_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    utm_epsg = EXCLUDED.utm_epsg,
                    bbox_utm = EXCLUDED.bbox_utm,
                    bbox_4326 = EXCLUDED.bbox_4326;
            """),
            {
                "aoi_id": payload.aoi_id,
                "name": payload.name,
                "utm_epsg": utm_code,
                "wkt": wkt_4326,
            },
        )

    return {
        "status": "success",
        "message": f"AOI '{payload.aoi_id}' registered successfully.",
        "utm_epsg": utm_code,
    }


@app.post("/api/query", response_model=PipelineResponse)
def execute_query(payload: QueryRequest) -> PipelineResponse:
    """Execute neuro-symbolic natural language spatial query."""
    orchestrator = GeoAgentOrchestrator()
    response = orchestrator.execute(
        user_query=payload.query,
        aoi_id=payload.aoi_id,
        cleaning_mode=payload.cleaning_mode or "python_morph",
    )
    return response


@app.get("/api/export/gpkg/{aoi_id}")
def export_geopackage(aoi_id: str) -> FileResponse:
    """Export all AOI layers (boundary, waterways, roads, buildings, VLM features) into a single QGIS-ready GeoPackage."""
    engine = get_readonly_engine()
    temp_dir = Path(tempfile.gettempdir())
    gpkg_path = temp_dir / f"{aoi_id}_terrasql.gpkg"

    if gpkg_path.exists():
        gpkg_path.unlink()

    layers_written = 0
    with engine.connect() as conn:
        # Check if AOI exists
        aoi_row = conn.execute(
            text("SELECT aoi_id, name, utm_epsg FROM aois WHERE aoi_id = :aoi_id;"),
            {"aoi_id": aoi_id},
        ).fetchone()

        if not aoi_row:
            raise HTTPException(status_code=404, detail=f"AOI '{aoi_id}' not found in database.")

        # 1. AOI Boundary
        gdf_aoi = gpd.read_postgis(
            "SELECT aoi_id, name, utm_epsg, bbox_4326 AS geometry FROM aois WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
        if not gdf_aoi.empty:
            gdf_aoi.to_file(gpkg_path, layer="aoi_boundary", driver="GPKG")
            layers_written += 1

        # 2. OSM Waterways
        gdf_water = gpd.read_postgis(
            "SELECT id, aoi_id, name, waterway_type, geom_4326 AS geometry FROM osm_waterways WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
        if not gdf_water.empty:
            gdf_water.to_file(gpkg_path, layer="osm_waterways", driver="GPKG")
            layers_written += 1

        # 3. OSM Roads
        gdf_roads = gpd.read_postgis(
            "SELECT id, aoi_id, name, highway_type, geom_4326 AS geometry FROM osm_roads WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
        if not gdf_roads.empty:
            gdf_roads.to_file(gpkg_path, layer="osm_roads", driver="GPKG")
            layers_written += 1

        # 4. OSM Buildings
        gdf_buildings = gpd.read_postgis(
            "SELECT id, aoi_id, name, building_type, area_sqm, geom_4326 AS geometry FROM osm_buildings WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
        if not gdf_buildings.empty:
            gdf_buildings.to_file(gpkg_path, layer="osm_buildings", driver="GPKG")
            layers_written += 1

        # 5. VLM Extracted Features
        gdf_vlm = gpd.read_postgis(
            "SELECT id, aoi_id, class_label, cleaning_mode, confidence, area_sqm, vertex_count, geom_4326 AS geometry FROM vlm_extracted_features WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
        if not gdf_vlm.empty:
            gdf_vlm.to_file(gpkg_path, layer="vlm_extracted_features", driver="GPKG")
            layers_written += 1

    if layers_written == 0 or not gpkg_path.exists():
        raise HTTPException(status_code=404, detail=f"No geographic layers found for AOI '{aoi_id}'.")

    return FileResponse(
        path=str(gpkg_path),
        filename=f"{aoi_id}_terrasql.gpkg",
        media_type="application/geopackage+sqlite3",
    )
