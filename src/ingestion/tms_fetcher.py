from __future__ import annotations
import io
import math
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
import mercantile
import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.warp import calculate_default_transform, reproject
import requests
from src.ingestion.crs_utils import get_utm_epsg

ESRI_WORLD_IMAGERY_URL = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
)

DEFAULT_HEADERS = {
    "User-Agent": "TerraSQL/1.0 (Geospatial Research Engine; mailto:research@terrasql.local)"
}


def _download_single_tile(
    tile: mercantile.Tile,
    session: requests.Session,
    tms_url_template: str,
) -> tuple[mercantile.Tile, Image.Image | None]:
    url = tms_url_template.format(z=tile.z, y=tile.y, x=tile.x)
    try:
        resp = session.get(url, headers=DEFAULT_HEADERS, timeout=12)
        if resp.status_code == 200:
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            return tile, img
    except Exception:
        pass
    return tile, None


def fetch_tms_aoi(
    bbox_4326: tuple[float, float, float, float],
    output_path: Path | str,
    zoom: int = 18,
    target_epsg: int | None = None,
    tms_url_template: str = ESRI_WORLD_IMAGERY_URL,
    max_workers: int = 8,
) -> Path:
    """
    Fetch satellite imagery tiles from a TMS service across a bounding box,
    stitch them in EPSG:3857, reproject to target UTM projection, and write
    a standard GeoTIFF.

    bbox_4326: (min_lon, min_lat, max_lon, max_lat)
    """
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    min_lon, min_lat, max_lon, max_lat = bbox_4326
    if target_epsg is None:
        center_lon = (min_lon + max_lon) / 2.0
        center_lat = (min_lat + max_lat) / 2.0
        target_epsg = get_utm_epsg(center_lon, center_lat)

    tiles = list(mercantile.tiles(min_lon, min_lat, max_lon, max_lat, zooms=zoom))
    if not tiles:
        raise ValueError(f"No TMS tiles found for bbox {bbox_4326} at zoom {zoom}")

    # Determine pixel grid dimensions
    x_coords = [t.x for t in tiles]
    y_coords = [t.y for t in tiles]
    min_x, max_x = min(x_coords), max(x_coords)
    min_y, max_y = min(y_coords), max(y_coords)
    width_tiles = (max_x - min_x) + 1
    height_tiles = (max_y - min_y) + 1

    tile_size = 256
    stitched_img = Image.new("RGB", (width_tiles * tile_size, height_tiles * tile_size))

    # Download tiles in parallel
    session = requests.Session()
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(_download_single_tile, t, session, tms_url_template)
            for t in tiles
        ]
        for f in futures:
            tile, img = f.result()
            if img is not None:
                offset_x = (tile.x - min_x) * tile_size
                offset_y = (tile.y - min_y) * tile_size
                stitched_img.paste(img, (offset_x, offset_y))

    # Calculate geographic bounds in EPSG:3857 for the tile range
    nw_ul = mercantile.xy_bounds(min_x, min_y, zoom)
    se_br = mercantile.xy_bounds(max_x, max_y, zoom)
    merc_bounds = (nw_ul.left, se_br.bottom, se_br.right, nw_ul.top)

    src_transform = from_bounds(
        merc_bounds[0],
        merc_bounds[1],
        merc_bounds[2],
        merc_bounds[3],
        stitched_img.width,
        stitched_img.height,
    )
    src_crs = CRS.from_epsg(3857)
    dst_crs = CRS.from_epsg(target_epsg)

    # Convert PIL Image to numpy (channels, height, width)
    rgb_arr = np.array(stitched_img)
    src_data = np.transpose(rgb_arr, (2, 0, 1))

    # Calculate reprojected transform to target UTM
    dst_transform, dst_width, dst_height = calculate_default_transform(
        src_crs,
        dst_crs,
        stitched_img.width,
        stitched_img.height,
        *merc_bounds,
    )

    dst_data = np.zeros((3, dst_height, dst_width), dtype=np.uint8)

    # Reproject each band
    for band_idx in range(3):
        reproject(
            source=src_data[band_idx],
            destination=dst_data[band_idx],
            src_transform=src_transform,
            src_crs=src_crs,
            dst_transform=dst_transform,
            dst_crs=dst_crs,
            resampling=Resampling.bilinear,
        )

    # Write output GeoTIFF
    profile = {
        "driver": "GTiff",
        "height": dst_height,
        "width": dst_width,
        "count": 3,
        "dtype": "uint8",
        "crs": dst_crs,
        "transform": dst_transform,
        "compress": "deflate",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }

    with rasterio.open(out_file, "w", **profile) as dst:
        dst.write(dst_data)

    return out_file
