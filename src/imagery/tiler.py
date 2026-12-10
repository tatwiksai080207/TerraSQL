from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from rio_tiler.errors import TileOutsideBounds
from rio_tiler.io import Reader

from src.ingestion.validators import validate_geotiff_upload


class RasterTileNotFoundError(FileNotFoundError):
    """Raised when an imagery asset file is missing or unreadable."""


def get_raster_metadata(raster_path: Path | str) -> Dict[str, Any]:
    """Read real raster metadata, bounds, and band inventory using rio-tiler and rasterio."""
    path = Path(raster_path)
    if not path.exists():
        raise RasterTileNotFoundError(f"Raster file not found at {path}")

    meta = validate_geotiff_upload(path, enforce_aoi_quota=False)
    with Reader(str(path)) as dst:
        info = dst.info()
        meta["minzoom"] = int(getattr(dst, "minzoom", 10))
        meta["maxzoom"] = int(getattr(dst, "maxzoom", 20))
        meta["band_descriptions"] = list(getattr(info, "band_descriptions", []) or [])
    return meta


def _validate_selected_bands(dst: Reader, indexes: Optional[List[int]]) -> List[int]:
    band_cnt = int(dst.dataset.count)
    if indexes is None:
        return [1, 2, 3] if band_cnt >= 3 else [1]
    if not indexes:
        raise ValueError("At least one 1-based band index is required.")
    invalid = [b for b in indexes if b < 1 or b > band_cnt]
    if invalid:
        raise ValueError(f"Requested band index {invalid} out of range 1..{band_cnt}.")
    return indexes


def _rescale_for_png(img_data: Any) -> Any:
    """Safely normalize uint16/float imagery (e.g. Sentinel-2 L2A) to viewable uint8 for PNG rendering."""
    arr = img_data.data
    if arr.dtype != np.uint8:
        max_val = float(np.nanmax(arr)) if arr.size else 255.0
        if max_val > 255.0:
            return img_data.rescale(in_range=((0, 3500),), out_range=((0, 255),), out_dtype="uint8")
        if max_val <= 1.5:
            return img_data.rescale(in_range=((0.0, 1.0),), out_range=((0, 255),), out_dtype="uint8")
        return img_data.rescale(in_range=((0, 255),), out_range=((0, 255),), out_dtype="uint8")
    return img_data


def render_raster_tile(
    raster_path: Path | str,
    z: int,
    x: int,
    y: int,
    indexes: Optional[List[int]] = None,
    tilesize: int = 256,
) -> Optional[bytes]:
    """Render an XYZ Web Mercator PNG tile using rio-tiler (returns None when outside bounds)."""
    path = Path(raster_path)
    if not path.exists():
        raise RasterTileNotFoundError(f"Raster file not found at {path}")

    with Reader(str(path)) as dst:
        selected = _validate_selected_bands(dst, indexes)
        try:
            tile_img = dst.tile(x, y, z, tilesize=tilesize, indexes=selected)
        except TileOutsideBounds:
            return None

        tile_img = _rescale_for_png(tile_img)
        return tile_img.render(img_format="PNG")


def render_raster_preview(
    raster_path: Path | str,
    indexes: Optional[List[int]] = None,
    max_size: int = 512,
) -> bytes:
    """Render an RGB or false-color overview PNG of a GeoTIFF using rio-tiler."""
    path = Path(raster_path)
    if not path.exists():
        raise RasterTileNotFoundError(f"Raster file not found at {path}")

    with Reader(str(path)) as dst:
        selected = _validate_selected_bands(dst, indexes)
        preview = dst.preview(max_size=max_size, indexes=selected)
        preview = _rescale_for_png(preview)
        return preview.render(img_format="PNG")
