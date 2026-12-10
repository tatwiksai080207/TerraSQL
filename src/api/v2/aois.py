from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.api.deps import record_audit_log
from src.auth.dependencies import (
    AuthenticatedUser,
    check_aoi_access,
    get_current_user,
    get_optional_user,
    require_project_access,
)
from src.config import settings
from src.ingestion.aoi_service import (
    AOIConflictError,
    create_aoi_record_pending,
    ingest_uploaded_vector_to_layer,
    register_uploaded_geotiff,
    run_aoi_ingestion_job,
)
from src.ingestion.geocoder import geocode_query
from src.ingestion.stac_search import search_stac_scenes
from src.ingestion.validators import UploadValidationError, validate_aoi_bbox
from src.workers.celery_app import dispatch_background_job

router = APIRouter(prefix="/api/v2", tags=["Global AOIs, Geocoding & Uploads"])


class GlobalAOICreateRequest(BaseModel):
    aoi_id: str = Field(..., pattern="^[a-zA-Z0-9_-]{3,64}$")
    name: str = Field(..., min_length=2, max_length=160)
    project_id: Optional[str] = "proj_terrasql_demo"
    bbox: Optional[List[float]] = None
    geometry: Optional[Dict[str, Any]] = None
    imagery_source: str = Field(
        default="stac_auto",
        pattern="^(stac_auto|stac_naip|stac_sentinel2|osm_only|uploaded_geotiff)$",
    )
    stac_collection: Optional[str] = None
    stac_item_id: Optional[str] = None
    max_cloud_cover: float = Field(default=35.0, ge=0.0, le=100.0)
    ingest_osm: bool = True


class STACSearchRequest(BaseModel):
    bbox: List[float] = Field(..., min_length=4, max_length=4)
    collections: Optional[List[str]] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    max_cloud_cover: Optional[float] = 35.0
    limit: int = Field(default=10, ge=1, le=25)


@router.get("/geocode")
def search_places(q: str = Query(..., min_length=2, max_length=200)) -> Dict[str, Any]:
    """Search global places or parse coordinates cleanly via configured geocoder."""
    try:
        matches = geocode_query(q)
        return {"query": q, "results": matches}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Geocoding lookup failed: {exc}") from exc


@router.post("/aois/stac/search")
def query_stac_catalog(payload: STACSearchRequest) -> Dict[str, Any]:
    """Search Microsoft Planetary Computer STAC imagery scenes with date/cloud filters."""
    try:
        bbox_4326, area_sqkm = validate_aoi_bbox(payload.bbox)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        scenes = search_stac_scenes(
            bbox_4326=bbox_4326,
            collections=payload.collections,
            start_date=payload.start_date,
            end_date=payload.end_date,
            max_cloud_cover=payload.max_cloud_cover,
            limit=payload.limit,
        )
        return {"bbox_4326": list(bbox_4326), "area_sqkm": area_sqkm, "scenes": scenes}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"STAC catalog search failed: {exc}") from exc


@router.post("/aois", status_code=status.HTTP_202_ACCEPTED)
def create_and_ingest_aoi(
    payload: GlobalAOICreateRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Register an AOI globally and dispatch asynchronous ingestion (AOI stays 'ingesting' until finished)."""
    project_id = payload.project_id or "proj_terrasql_demo"
    require_project_access(project_id, user, min_permission="editor")

    try:
        reg = create_aoi_record_pending(
            aoi_id=payload.aoi_id.strip().lower(),
            name=payload.name.strip(),
            bbox_4326=payload.bbox,
            geometry_geojson=payload.geometry,
            project_id=payload.project_id or "proj_terrasql_demo",
            owner_id=user.id if user else None,
            source_type=payload.imagery_source,
        )
    except AOIConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    bbox_tuple = tuple(reg["bbox_4326"])
    job_params = {
        "bbox_4326": list(bbox_tuple),
        "utm_epsg": reg["utm_epsg"],
        "imagery_source": payload.imagery_source,
        "stac_collection": payload.stac_collection,
        "stac_item_id": payload.stac_item_id,
        "max_cloud_cover": payload.max_cloud_cover,
        "ingest_osm": payload.ingest_osm,
    }
    job = dispatch_background_job(
        job_type="aoi_ingestion",
        aoi_id=reg["aoi_id"],
        project_id=payload.project_id or "proj_terrasql_demo",
        user_id=user.id if user else None,
        queue_name="cpu",
        params=job_params,
        celery_task_name="src.workers.tasks.run_aoi_ingestion_task",
        embedded_fn=lambda jid: run_aoi_ingestion_job(
            job_id=jid,
            aoi_id=reg["aoi_id"],
            bbox_4326=(float(bbox_tuple[0]), float(bbox_tuple[1]), float(bbox_tuple[2]), float(bbox_tuple[3])),
            utm_epsg=int(reg["utm_epsg"]),
            imagery_source=payload.imagery_source,
            stac_collection=payload.stac_collection,
            stac_item_id=payload.stac_item_id,
            max_cloud_cover=payload.max_cloud_cover,
            ingest_osm=payload.ingest_osm,
            project_id=payload.project_id or "proj_terrasql_demo",
        ),
    )

    record_audit_log(
        action="aoi.create_async",
        user_id=user.id if user else None,
        project_id=payload.project_id,
        aoi_id=reg["aoi_id"],
        detail=f"utm=EPSG:{reg['utm_epsg']}, area={reg['area_sqkm']}km2",
        request=request,
    )
    return {
        "aoi_id": reg["aoi_id"],
        "status": "ingesting",
        "utm_epsg": reg["utm_epsg"],
        "area_sqkm": reg["area_sqkm"],
        "job": job,
    }


def _save_validated_upload(file: UploadFile, dest_dir: Path) -> Path:
    safe_name = Path(file.filename or "upload.bin").name
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = (dest_dir / f"{uuid.uuid4().hex}_{safe_name}").resolve()
    if target.parent != dest_dir.resolve():
        raise HTTPException(status_code=400, detail="Unsafe upload filename.")

    max_bytes = int(settings.MAX_UPLOAD_MB * 1024 * 1024)
    total = 0
    try:
        with target.open("xb") as out:
            while chunk := file.file.read(1024 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds MAX_UPLOAD_MB limit ({settings.MAX_UPLOAD_MB} MB).",
                    )
                out.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target


@router.post("/aois/{aoi_id}/upload/geotiff")
def upload_aoi_geotiff(
    aoi_id: str,
    request: Request,
    file: UploadFile = File(...),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Upload and validate a GeoTIFF raster asset directly for an AOI."""
    check_aoi_access(aoi_id, user, require_write=True)
    upload_dir = Path(settings.UPLOAD_DIR) / aoi_id / "rasters"
    saved = _save_validated_upload(file, upload_dir)
    try:
        res = register_uploaded_geotiff(aoi_id=aoi_id, file_path=saved)
    except UploadValidationError as exc:
        saved.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record_audit_log(
        action="aoi.upload_geotiff",
        user_id=user.id if user else None,
        aoi_id=aoi_id,
        detail=saved.name,
        request=request,
    )
    return {"aoi_id": aoi_id, "status": "uploaded", **res}


@router.post("/aois/{aoi_id}/upload/vector")
def upload_aoi_vector_layer(
    aoi_id: str,
    request: Request,
    layer_name: str = Form(...),
    file: UploadFile = File(...),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Upload GeoJSON, KML, GeoPackage (.gpkg), or Shapefile (.zip) and create a PostGIS layer."""
    check_aoi_access(aoi_id, user, require_write=True)
    upload_dir = Path(settings.UPLOAD_DIR) / aoi_id / "vectors"
    saved = _save_validated_upload(file, upload_dir)
    try:
        res = ingest_uploaded_vector_to_layer(
            aoi_id=aoi_id,
            file_path=saved,
            layer_name=layer_name.strip(),
            user_id=user.id if user else None,
        )
    except UploadValidationError as exc:
        saved.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record_audit_log(
        action="aoi.upload_vector",
        user_id=user.id if user else None,
        aoi_id=aoi_id,
        detail=f"{layer_name} ({res['feature_count']} features)",
        request=request,
    )
    return {"aoi_id": aoi_id, "status": "uploaded", **res}


@router.get("/aois/{aoi_id}/status")
def get_aoi_ingestion_status(
    aoi_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Return full AOI status, ingestion warnings/errors, and active imagery asset provenance."""
    check_aoi_access(aoi_id, user, require_write=False)
    eng = get_admin_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT a.aoi_id, a.name, a.source_type, a.gsd_meters, a.utm_epsg,
                       a.status, a.ingestion_error, a.imagery_id,
                       i.provider, i.collection_name, i.item_id, i.acquired_at,
                       i.cloud_cover, i.band_names
                FROM aois a
                LEFT JOIN imagery_assets i ON a.imagery_id = i.id
                WHERE a.aoi_id = :aoi;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"AOI '{aoi_id}' not found.")
    return {
        "aoi_id": row.aoi_id,
        "name": row.name,
        "status": row.status,
        "ingestion_error": row.ingestion_error,
        "utm_epsg": row.utm_epsg,
        "gsd_meters": row.gsd_meters,
        "source_type": row.source_type,
        "imagery_id": row.imagery_id,
        "active_imagery": {
            "id": row.imagery_id,
            "provider": row.provider,
            "collection": row.collection_name,
            "item_id": row.item_id,
            "acquired_at": row.acquired_at.isoformat() if row.acquired_at else None,
            "cloud_cover": row.cloud_cover,
            "band_names": row.band_names or [],
        }
        if row.imagery_id
        else None,
    }


@router.delete("/aois/{aoi_id}")
def delete_aoi(
    aoi_id: str,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, str]:
    """Delete a non-core AOI and cascade its local layers (protects reference benchmarks)."""
    if aoi_id in ("houston_tanks", "bengaluru_peenya"):
        raise HTTPException(status_code=403, detail="Cannot delete core benchmark study areas.")
    check_aoi_access(aoi_id, user, require_write=True)
    eng = get_admin_engine()
    with eng.begin() as conn:
        for tbl in ("osm_waterways", "osm_roads", "osm_buildings", "vlm_extracted_features", "extraction_cache_log"):
            conn.execute(text(f"DELETE FROM {tbl} WHERE aoi_id = :aoi;"), {"aoi": aoi_id})
        conn.execute(text("DELETE FROM aois WHERE aoi_id = :aoi;"), {"aoi": aoi_id})
    upload_folder = Path(settings.UPLOAD_DIR) / aoi_id
    if upload_folder.exists():
        shutil.rmtree(upload_folder, ignore_errors=True)
    record_audit_log(action="aoi.delete", user_id=user.id if user else None, aoi_id=aoi_id, request=request)
    return {"status": "deleted", "aoi_id": aoi_id}
