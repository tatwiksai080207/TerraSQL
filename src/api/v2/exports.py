from __future__ import annotations

from shutil import rmtree
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from src.api.deps import record_audit_log
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_optional_user
from src.services.exporter import ExportError, export_aoi_data
from src.services.report_generator import generate_aoi_report

router = APIRouter(prefix="/api/v2", tags=["Exports & Scientific Reports"])


class ReportGenerateRequest(BaseModel):
    aoi_id: str
    format: str = Field(default="pdf", pattern="^(pdf|html)$")
    project_title: str = Field(default="TerraSQL 2.0 Spatial Intelligence Report", max_length=160)
    map_screenshot_data_url: Optional[str] = None


@router.get("/exports/{aoi_id}")
def download_exported_dataset(
    aoi_id: str,
    request: Request,
    format: str = Query(
        default="geojson",
        pattern="^(geojson|gpkg|shapefile|kml|csv|xlsx|excel|geotiff)$",
    ),
    layer: str = Query(default="vlm_extracted_features"),
    feature_ids: Optional[str] = Query(default=None, description="Comma-separated selected feature IDs"),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> FileResponse:
    """Export complete layer, full AOI GeoPackage, Excel workbook, raster GeoTIFF, or selected features."""
    check_aoi_access(aoi_id, user, require_write=False)
    selected_ids: Optional[List[int]] = None
    if feature_ids:
        try:
            selected_ids = [int(x.strip()) for x in feature_ids.split(",") if x.strip()]
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="feature_ids must be comma-separated integers.") from exc

    try:
        out_path, filename, media_type = export_aoi_data(
            aoi_id=aoi_id,
            fmt=format,
            layer=layer,
            feature_ids=selected_ids,
        )
    except ExportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record_audit_log(
        action=f"export.{format}",
        user_id=user.id if user else None,
        aoi_id=aoi_id,
        detail=f"layer={layer}",
        request=request,
    )
    return FileResponse(
        path=str(out_path), filename=filename, media_type=media_type,
        background=BackgroundTask(rmtree, out_path.parent),
    )


@router.post("/reports/generate")
def generate_report_endpoint(
    payload: ReportGenerateRequest,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> FileResponse:
    """Generate and download a real data-backed PDF or HTML scientific report."""
    check_aoi_access(payload.aoi_id, user, require_write=False)
    try:
        out_path, filename, media_type = generate_aoi_report(
            aoi_id=payload.aoi_id,
            fmt=payload.format,
            project_title=payload.project_title,
            map_screenshot_data_url=payload.map_screenshot_data_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    record_audit_log(
        action=f"report.{payload.format}",
        user_id=user.id if user else None,
        aoi_id=payload.aoi_id,
        detail=payload.project_title,
        request=request,
    )
    return FileResponse(path=str(out_path), filename=filename, media_type=media_type)
