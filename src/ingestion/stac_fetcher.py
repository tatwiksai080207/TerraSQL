from __future__ import annotations
from pathlib import Path
import numpy as np
import planetary_computer
from pystac_client import Client
from pyproj import Transformer
import rasterio
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject
from rasterio.windows import from_bounds
from src.ingestion.crs_utils import get_utm_epsg
from src.ingestion.tms_fetcher import fetch_tms_aoi

PLANETARY_COMPUTER_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"


def fetch_planetary_computer_naip(
    bbox_4326: tuple[float, float, float, float],
    output_path: Path | str,
    target_epsg: int | None = None,
) -> Path:
    """
    Fetch sub-meter NAIP imagery from Microsoft Planetary Computer STAC for a given bounding box.
    Falls back gracefully to high-resolution TMS if STAC returns no scenes or is unreachable.

    bbox_4326: (min_lon, min_lat, max_lon, max_lat)
    """
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    min_lon, min_lat, max_lon, max_lat = bbox_4326
    if target_epsg is None:
        center_lon = (min_lon + max_lon) / 2.0
        center_lat = (min_lat + max_lat) / 2.0
        target_epsg = get_utm_epsg(center_lon, center_lat)

    stac_success = False
    try:
        client = Client.open(
            PLANETARY_COMPUTER_STAC_URL,
            modifier=planetary_computer.sign_inplace,
        )
        search = client.search(
            collections=["naip"],
            bbox=list(bbox_4326),
            limit=5,
        )
        items = list(search.items())

        if items:
            # Pick the most recent item covering the area
            items.sort(key=lambda x: x.datetime or x.properties.get("datetime", ""), reverse=True)
            item = items[0]
            signed_asset = item.assets["image"]
            asset_href = signed_asset.href

            with rasterio.open(asset_href) as src:
                src_crs = src.crs
                # Transform bbox to native NAIP raster CRS
                t_to_src = Transformer.from_crs("EPSG:4326", src_crs, always_xy=True)
                src_min_x, src_min_y = t_to_src.transform(min_lon, min_lat)
                src_max_x, src_max_y = t_to_src.transform(max_lon, max_lat)

                win_min_x = min(src_min_x, src_max_x)
                win_max_x = max(src_min_x, src_max_x)
                win_min_y = min(src_min_y, src_max_y)
                win_max_y = max(src_min_y, src_max_y)

                # Add 5% buffer around window
                buf_x = (win_max_x - win_min_x) * 0.05
                buf_y = (win_max_y - win_min_y) * 0.05
                read_window = from_bounds(
                    win_min_x - buf_x,
                    win_min_y - buf_y,
                    win_max_x + buf_x,
                    win_max_y + buf_y,
                    src.transform,
                )

                # Read first 3 bands (RGB)
                rgb_data = src.read([1, 2, 3], window=read_window, boundless=True, fill_value=0)
                win_transform = src.window_transform(read_window)

                dst_crs = CRS.from_epsg(target_epsg)
                dst_transform, dst_width, dst_height = calculate_default_transform(
                    src_crs,
                    dst_crs,
                    rgb_data.shape[2],
                    rgb_data.shape[1],
                    left=win_min_x - buf_x,
                    bottom=win_min_y - buf_y,
                    right=win_max_x + buf_x,
                    top=win_max_y + buf_y,
                )

                dst_data = np.zeros((3, dst_height, dst_width), dtype=rgb_data.dtype)
                for i in range(3):
                    reproject(
                        source=rgb_data[i],
                        destination=dst_data[i],
                        src_transform=win_transform,
                        src_crs=src_crs,
                        dst_transform=dst_transform,
                        dst_crs=dst_crs,
                        resampling=Resampling.bilinear,
                    )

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

                stac_success = True
    except Exception as e:
        print(f"[WARN] Planetary Computer STAC NAIP fetch encountered: {e}. Falling back to TMS.")
        stac_success = False

    if not stac_success:
        # Graceful fallback to sub-meter Esri satellite imagery
        fetch_tms_aoi(
            bbox_4326=bbox_4326,
            output_path=out_file,
            zoom=18,
            target_epsg=target_epsg,
        )

    return out_file
