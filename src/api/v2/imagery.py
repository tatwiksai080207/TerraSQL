from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.api.deps import record_audit_log
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_current_user, get_optional_user
from src.config import settings
from src.imagery.spectral import (
    SpectralBandError,
    compute_imagery_change_detection,
    compute_spectral_index,
    infer_band_map,
    list_supported_indices,
)
from src.imagery.tiler import render_raster_preview
from src.ingestion.stac_search import download_stac_scene_to_geotiff

router = APIRouter(prefix="/api/v2/imagery", tags=["Historical Imagery & Remote Sensing"])


class FetchHistoricalSceneRequest(BaseModel):
    collection: str = Field(default="sentinel-2-l2a", pattern="^(sentinel-2-l2a|naip)$")
    item_id: Optional[str] = None
    max_cloud_cover: float = Field(default=35.0, ge=0.0, le=100.0)


class SpectralIndexRequest(BaseModel):
    index: str = Field(..., pattern="^(NDVI|NDWI|NDBI|ndvi|ndwi|ndbi)$")


class ChangeDetectionRequest(BaseModel):
    before_imagery_id: str
    after_imagery_id: str
    mode: str = Field(
        default="vegetation_change",
        pattern="^(vegetation_change|water_change|built_change|rgb_radiometric)$",
    )


@router.get("/{aoi_id}")
def list_aoi_imagery_assets(
    aoi_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """List active and historical satellite/aerial imagery scenes with spectral band capability metadata."""
    check_aoi_access(aoi_id, user, require_write=False)
    eng = get_admin_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, provider, collection_name, item_id, acquired_at, cloud_cover,
                       gsd_meters, band_names, crs_epsg, file_path, is_active, created_at
                FROM imagery_assets
                WHERE aoi_id = :aoi
                ORDER BY acquired_at DESC NULLS LAST, created_at DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

    scenes = []
    for r in rows:
        bands = r.band_names or []
        supported_indices: List[str] = []
        if Path(r.file_path).exists():
            try:
                bmap = infer_band_map(r.file_path, band_names=bands)
                supported_indices = list_supported_indices(bmap)
            except Exception:
                supported_indices = []

        scenes.append(
            {
                "id": r.id,
                "provider": r.provider,
                "collection": r.collection_name,
                "item_id": r.item_id,
                "acquired_at": r.acquired_at.isoformat() if r.acquired_at else None,
                "cloud_cover": r.cloud_cover,
                "gsd_meters": r.gsd_meters,
                "band_names": bands,
                "supported_indices": supported_indices,
                "crs_epsg": r.crs_epsg,
                "is_active": bool(r.is_active),
                "limitations": (
                    "RGB optical bands only; multispectral vegetation/water/built indices require NIR/SWIR bands."
                    if not supported_indices
                    else f"Supports {', '.join(supported_indices)}"
                ),
            }
        )

    return {"aoi_id": aoi_id, "scenes": scenes}


@router.post("/{aoi_id}/fetch-scene")
def fetch_and_attach_stac_scene(
    aoi_id: str,
    payload: FetchHistoricalSceneRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Download a historical STAC scene and register it alongside existing AOI imagery for comparison."""
    check_aoi_access(aoi_id, user, require_write=True)
    eng = get_admin_engine()
    with eng.connect() as conn:
        aoi = conn.execute(
            text(
                """
                SELECT aoi_id, project_id, utm_epsg,
                       ST_XMin(bbox_4326) AS minx, ST_YMin(bbox_4326) AS miny,
                       ST_XMax(bbox_4326) AS maxx, ST_YMax(bbox_4326) AS maxy
                FROM aois WHERE aoi_id = :aoi;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()
    if not aoi:
        raise HTTPException(status_code=404, detail=f"AOI '{aoi_id}' not found.")

    bbox = (float(aoi.minx), float(aoi.miny), float(aoi.maxx), float(aoi.maxy))
    scene_slug = (payload.item_id or uuid.uuid4().hex[:8]).replace("/", "_")[:48]
    out_tif = Path(settings.DATA_DIR) / "aois" / aoi_id / f"hist_{scene_slug}.tif"

    try:
        meta = download_stac_scene_to_geotiff(
            bbox_4326=bbox,
            output_path=out_tif,
            collection=payload.collection,
            item_id=payload.item_id,
            target_epsg=int(aoi.utm_epsg),
            max_cloud_cover=payload.max_cloud_cover,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed retrieving STAC scene: {exc}") from exc

    img_id = f"img_{aoi_id}_{uuid.uuid4().hex[:8]}"
    wkt_box = f"POLYGON(({bbox[0]} {bbox[1]}, {bbox[2]} {bbox[1]}, {bbox[2]} {bbox[3]}, {bbox[0]} {bbox[3]}, {bbox[0]} {bbox[1]}))"
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO imagery_assets (
                    id, aoi_id, project_id, provider, collection_name, item_id,
                    acquired_at, cloud_cover, gsd_meters, band_names, crs_epsg,
                    file_path, bbox_4326, metadata_json, is_active
                )
                VALUES (
                    :id, :aoi, :pid, 'planetary_computer_stac', :col, :iid,
                    :acq, :cc, :gsd, CAST(:bands AS jsonb), :epsg,
                    :fpath, ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326),
                    '{"historical": true}'::jsonb, FALSE
                );
                """
            ),
            {
                "id": img_id,
                "aoi": aoi_id,
                "pid": aoi.project_id or "proj_terrasql_demo",
                "col": meta["collection"],
                "iid": meta["item_id"],
                "acq": meta.get("acquired_at"),
                "cc": meta.get("cloud_cover"),
                "gsd": meta["gsd_meters"],
                "bands": json.dumps(meta["band_names"]),
                "epsg": meta["utm_epsg"],
                "fpath": meta["file_path"],
                "wkt": wkt_box,
            },
        )
    record_audit_log(action="imagery.fetch_historical", user_id=user.id if user else None, aoi_id=aoi_id, detail=meta["item_id"], request=request)
    return {"imagery_id": img_id, "aoi_id": aoi_id, **meta}


@router.get("/{imagery_id}/composite.png")
def get_false_color_composite(
    imagery_id: str,
    preset: str = Query(default="natural_rgb", pattern="^(natural_rgb|false_color_ir|swir_urban)$"),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Response:
    """Render natural RGB, False Color IR (NIR-R-G), or SWIR Urban composite preview PNG."""
    eng = get_admin_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT aoi_id, file_path, band_names FROM imagery_assets WHERE id = :id;"),
            {"id": imagery_id},
        ).fetchone()
    if not row or not Path(row.file_path).exists():
        raise HTTPException(status_code=404, detail="Imagery asset or raster file not found.")
    check_aoi_access(row.aoi_id, user, require_write=False)

    bmap = infer_band_map(row.file_path, band_names=row.band_names or [])
    if preset == "false_color_ir":
        if not all(k in bmap for k in ("nir", "red", "green")):
            raise HTTPException(status_code=400, detail="False Color IR composite requires NIR, Red, and Green bands.")
        indexes = [bmap["nir"], bmap["red"], bmap["green"]]
    elif preset == "swir_urban":
        if not all(k in bmap for k in ("swir1", "nir", "red")):
            raise HTTPException(status_code=400, detail="SWIR Urban composite requires SWIR1, NIR, and Red bands.")
        indexes = [bmap["swir1"], bmap["nir"], bmap["red"]]
    else:
        indexes = [bmap.get("red", 1), bmap.get("green", 2), bmap.get("blue", 3)]

    png = render_raster_preview(row.file_path, indexes=indexes, max_size=640)
    return Response(content=png, media_type="image/png")


@router.post("/{imagery_id}/spectral-index")
def compute_scene_spectral_index(
    imagery_id: str,
    payload: SpectralIndexRequest,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Compute scientific NDVI, NDWI, or NDBI cleanly (rejects RGB-only imagery with HTTP 400)."""
    eng = get_admin_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT aoi_id, file_path, band_names, acquired_at, collection_name FROM imagery_assets WHERE id = :id;"),
            {"id": imagery_id},
        ).fetchone()
    if not row or not Path(row.file_path).exists():
        raise HTTPException(status_code=404, detail="Imagery asset not found.")
    check_aoi_access(row.aoi_id, user, require_write=False)

    out_dir = Path(settings.OUTPUT_DIR) / row.aoi_id / "spectral"
    try:
        res = compute_spectral_index(
            raster_path=row.file_path,
            index_name=payload.index,
            output_dir=out_dir,
            band_names=row.band_names or [],
        )
    except SpectralBandError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    png_name = Path(res["preview_png_path"]).name
    return {
        "imagery_id": imagery_id,
        "aoi_id": row.aoi_id,
        "collection": row.collection_name,
        "acquired_at": row.acquired_at.isoformat() if row.acquired_at else None,
        "preview_url": f"/api/v2/imagery/artifacts/{row.aoi_id}/{png_name}",
        **res,
    }


@router.post("/{aoi_id}/change-detection")
def run_change_detection(
    aoi_id: str,
    payload: ChangeDetectionRequest,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Compute CRS-aligned multi-date spectral change detection across two imagery scenes."""
    check_aoi_access(aoi_id, user, require_write=False)
    eng = get_admin_engine()
    with eng.connect() as conn:
        before = conn.execute(
            text("SELECT id, file_path, band_names, acquired_at, collection_name FROM imagery_assets WHERE id = :id AND aoi_id = :aoi;"),
            {"id": payload.before_imagery_id, "aoi": aoi_id},
        ).fetchone()
        after = conn.execute(
            text("SELECT id, file_path, band_names, acquired_at, collection_name FROM imagery_assets WHERE id = :id AND aoi_id = :aoi;"),
            {"id": payload.after_imagery_id, "aoi": aoi_id},
        ).fetchone()
    if not before or not after:
        raise HTTPException(status_code=404, detail="Both before and after imagery scenes must belong to this AOI.")

    out_dir = Path(settings.OUTPUT_DIR) / aoi_id / "spectral"
    try:
        res = compute_imagery_change_detection(
            before_path=before.file_path,
            after_path=after.file_path,
            mode=payload.mode,
            output_dir=out_dir,
            before_bands=before.band_names or [],
            after_bands=after.band_names or [],
        )
    except SpectralBandError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    png_name = Path(res["preview_png_path"]).name
    return {
        "aoi_id": aoi_id,
        "before_acquired_at": before.acquired_at.isoformat() if before.acquired_at else None,
        "after_acquired_at": after.acquired_at.isoformat() if after.acquired_at else None,
        "before_collection": before.collection_name,
        "after_collection": after.collection_name,
        "preview_url": f"/api/v2/imagery/artifacts/{aoi_id}/{png_name}",
        **res,
    }


@router.get("/artifacts/{aoi_id}/{filename}")
def serve_spectral_artifact(
    aoi_id: str,
    filename: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> FileResponse:
    """Serve computed spectral index and change detection PNG images safely."""
    if "/" in aoi_id or "\\" in aoi_id or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid artifact path.")
    check_aoi_access(aoi_id, user, require_write=False)
    root = (Path(settings.OUTPUT_DIR) / aoi_id / "spectral").resolve()
    target = (root / filename).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid spectral artifact path.") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Spectral artifact PNG not found.")
    return FileResponse(path=str(target), media_type="image/png", headers={"Cache-Control": "private, no-store"})
