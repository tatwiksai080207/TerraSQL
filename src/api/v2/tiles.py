from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from PIL import Image
from sqlalchemy import text

from db.connection import get_admin_engine
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_optional_user
from src.imagery.tiler import (
    RasterTileNotFoundError,
    get_raster_metadata,
    render_raster_preview,
    render_raster_tile,
)

router = APIRouter(prefix="/api/v2/tiles", tags=["Raster Tile Server"])

def _build_transparent_tile() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (256, 256), (0, 0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


# Valid 256x256 transparent PNG so CesiumJS createImageBitmap() never throws InvalidStateError on outside tiles
_TRANSPARENT_1X1_PNG = _build_transparent_tile()


def _resolve_imagery_path(imagery_id: str, user: Optional[AuthenticatedUser]) -> tuple[str, Path]:
    eng = get_admin_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT id, aoi_id, file_path FROM imagery_assets WHERE id = :id;"),
            {"id": imagery_id},
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Imagery asset '{imagery_id}' not found.")
    check_aoi_access(row.aoi_id, user, require_write=False)
    p = Path(row.file_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"Raster file missing on disk for imagery '{imagery_id}'.")
    return row.aoi_id, p


def _parse_bands(bands: Optional[str]) -> Optional[List[int]]:
    if not bands:
        return None
    try:
        parsed = [int(b.strip()) for b in bands.split(",") if b.strip()]
        return parsed or None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="bands parameter must be comma-separated 1-based integers.") from exc


@router.get("/{imagery_id}/metadata")
def get_tile_metadata(
    imagery_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Return raster bounds, zoom levels, GSD, and spectral band inventory."""
    aoi_id, raster_path = _resolve_imagery_path(imagery_id, user)
    try:
        meta = get_raster_metadata(raster_path)
        return {"imagery_id": imagery_id, "aoi_id": aoi_id, **meta}
    except RasterTileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{imagery_id}/preview.png")
def get_raster_preview_png(
    imagery_id: str,
    bands: Optional[str] = Query(default=None, description="Comma-separated 1-based band indices e.g. '4,3,2'"),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Response:
    """Render an RGB or false-color PNG overview of an AOI GeoTIFF asset."""
    _, raster_path = _resolve_imagery_path(imagery_id, user)
    try:
        png_bytes = render_raster_preview(raster_path, indexes=_parse_bands(bands), max_size=640)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=png_bytes, media_type="image/png")


@router.get("/{imagery_id}/{z}/{x}/{y}.png")
def get_xyz_raster_tile(
    imagery_id: str,
    z: int,
    x: int,
    y: int,
    bands: Optional[str] = Query(default=None, description="Comma-separated band indices"),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Response:
    """Serve georeferenced Web Mercator XYZ tiles dynamically using rio-tiler."""
    _, raster_path = _resolve_imagery_path(imagery_id, user)
    try:
        png_bytes = render_raster_tile(raster_path, z=z, x=x, y=y, indexes=_parse_bands(bands))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if png_bytes is None:
        return Response(content=_TRANSPARENT_1X1_PNG, media_type="image/png", headers={"Cache-Control": "private, no-store"})
    return Response(content=png_bytes, media_type="image/png", headers={"Cache-Control": "private, no-store"})
