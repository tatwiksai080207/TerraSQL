from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import planetary_computer
import rasterio
from pyproj import Transformer
from pystac_client import Client
from rasterio.enums import Resampling
from rasterio.warp import Resampling as WarpResampling
from rasterio.warp import calculate_default_transform, reproject
from rasterio.windows import from_bounds

from src.ingestion.crs_utils import get_utm_epsg

logger = logging.getLogger(__name__)

STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"


def search_stac_scenes(
    bbox_4326: Tuple[float, float, float, float],
    collections: Optional[List[str]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    max_cloud_cover: Optional[float] = 35.0,
    limit: int = 12,
) -> List[Dict[str, Any]]:
    """Query Microsoft Planetary Computer STAC API with date, collection, and cloud filters."""
    cols = collections or ["sentinel-2-l2a", "naip"]
    client = Client.open(STAC_URL, modifier=planetary_computer.sign_inplace)

    search_kwargs: Dict[str, Any] = {
        "collections": cols,
        "bbox": list(bbox_4326),
        "limit": max(1, min(limit, 30)),
    }
    if start_date or end_date:
        s = start_date or "2018-01-01"
        e = end_date or "2026-12-31"
        search_kwargs["datetime"] = f"{s}/{e}"
    if max_cloud_cover is not None and "sentinel-2-l2a" in cols and "naip" not in cols:
        search_kwargs["query"] = {"eo:cloud_cover": {"lte": float(max_cloud_cover)}}

    search = client.search(**search_kwargs)
    items = list(search.items())
    items.sort(
        key=lambda x: str(x.datetime or x.properties.get("datetime", "")),
        reverse=True,
    )

    scenes: List[Dict[str, Any]] = []
    for item in items:
        props = item.properties or {}
        cc = props.get("eo:cloud_cover")
        if max_cloud_cover is not None and cc is not None and float(cc) > float(max_cloud_cover):
            continue

        col_id = str(item.collection_id or "")
        is_naip = col_id == "naip"
        gsd = 0.6 if is_naip else float(props.get("gsd", 10.0) or 10.0)
        bands = (
            ["Red", "Green", "Blue", "NIR"]
            if is_naip
            else ["B04 (Red)", "B03 (Green)", "B02 (Blue)", "B08 (NIR)", "B11 (SWIR1)"]
        )

        preview_asset = item.assets.get("rendered_preview") or item.assets.get("thumbnail")
        scenes.append(
            {
                "item_id": item.id,
                "collection": col_id,
                "acquired_at": (item.datetime.isoformat() if item.datetime else props.get("datetime")),
                "cloud_cover": round(float(cc), 2) if cc is not None else None,
                "gsd_meters": gsd,
                "band_names": bands,
                "bbox": list(item.bbox) if item.bbox else list(bbox_4326),
                "preview_url": preview_asset.href if preview_asset else None,
            }
        )
    return scenes


def download_stac_scene_to_geotiff(
    bbox_4326: Tuple[float, float, float, float],
    output_path: Path,
    collection: str = "sentinel-2-l2a",
    item_id: Optional[str] = None,
    target_epsg: Optional[int] = None,
    max_cloud_cover: float = 40.0,
) -> Dict[str, Any]:
    """Download and crop a real STAC scene (NAIP or Sentinel-2 L2A multispectral) into metric UTM GeoTIFF."""
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    min_lon, min_lat, max_lon, max_lat = bbox_4326
    utm_epsg = target_epsg or get_utm_epsg((min_lon + max_lon) / 2.0, (min_lat + max_lat) / 2.0)

    client = Client.open(STAC_URL, modifier=planetary_computer.sign_inplace)
    if item_id:
        search = client.search(collections=[collection], ids=[item_id], limit=1)
    else:
        search = client.search(collections=[collection], bbox=list(bbox_4326), limit=8)

    items = list(search.items())
    if collection == "sentinel-2-l2a":
        items = [
            it
            for it in items
            if it.properties.get("eo:cloud_cover") is None
            or float(it.properties.get("eo:cloud_cover", 100.0)) <= max_cloud_cover
        ]
    items.sort(
        key=lambda x: str(x.datetime or x.properties.get("datetime", "")),
        reverse=True,
    )
    if not items:
        raise FileNotFoundError(
            f"No matching STAC scenes found in '{collection}' for requested bounding box."
        )

    item = items[0]
    props = item.properties or {}

    if collection == "naip":
        href = item.assets["image"].href
        with rasterio.open(href) as src:
            tf = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            l, b = tf.transform(min_lon, min_lat)
            r, t = tf.transform(max_lon, max_lat)
            win = from_bounds(l, b, r, t, transform=src.transform)
            data = src.read(window=win, boundless=True, fill_value=0)
            win_tf = src.window_transform(win)
            dst_tf, dst_w, dst_h = calculate_default_transform(
                src.crs, f"EPSG:{utm_epsg}", int(data.shape[2]), int(data.shape[1]),
                left=l, bottom=b, right=r, top=t,
            )
            dst_arr = np.zeros((src.count, dst_h, dst_w), dtype=src.dtypes[0])
            for band in range(src.count):
                reproject(
                    source=data[band],
                    destination=dst_arr[band],
                    src_transform=win_tf,
                    src_crs=src.crs,
                    dst_transform=dst_tf,
                    dst_crs=f"EPSG:{utm_epsg}",
                    resampling=WarpResampling.bilinear,
                )
            with rasterio.open(
                out_file,
                "w",
                driver="GTiff",
                height=dst_h,
                width=dst_w,
                count=src.count,
                dtype=src.dtypes[0],
                crs=f"EPSG:{utm_epsg}",
                transform=dst_tf,
                compress="deflate",
            ) as dst:
                dst.write(dst_arr)
                dst.descriptions = ("Red", "Green", "Blue", "NIR")[: src.count]
        return {
            "item_id": item.id,
            "collection": collection,
            "acquired_at": item.datetime.isoformat() if item.datetime else props.get("datetime"),
            "cloud_cover": None,
            "gsd_meters": float(round(abs(dst_tf.a), 3)),
            "band_names": ["Red", "Green", "Blue", "NIR"][: int(dst_arr.shape[0])],
            "utm_epsg": utm_epsg,
            "file_path": str(out_file),
        }

    # Sentinel-2 L2A: read genuine spectral bands B04 (Red), B03 (Green), B02 (Blue), B08 (NIR), B11 (SWIR1)
    band_keys = [("B04", "Red"), ("B03", "Green"), ("B02", "Blue"), ("B08", "NIR"), ("B11", "SWIR1")]
    available_keys = [(k, lbl) for k, lbl in band_keys if k in item.assets]
    if len(available_keys) < 3:
        raise RuntimeError(f"Sentinel-2 item {item.id} lacks required RGB spectral assets.")

    ref_href = item.assets[available_keys[0][0]].href
    with rasterio.open(ref_href) as ref_src:
        tf = Transformer.from_crs("EPSG:4326", ref_src.crs, always_xy=True)
        l, b = tf.transform(min_lon, min_lat)
        r, t = tf.transform(max_lon, max_lat)
        win = from_bounds(l, b, r, t, transform=ref_src.transform)
        ref_data = ref_src.read(1, window=win, boundless=True, fill_value=0)
        win_tf = ref_src.window_transform(win)
        dst_tf, dst_w, dst_h = calculate_default_transform(
            ref_src.crs, f"EPSG:{utm_epsg}", ref_data.shape[1], ref_data.shape[0],
            left=l, bottom=b, right=r, top=t,
        )

    dst_stack = np.zeros((len(available_keys), dst_h, dst_w), dtype=np.uint16)
    for idx, (asset_key, _) in enumerate(available_keys):
        with rasterio.open(item.assets[asset_key].href) as bsrc:
            bwin = from_bounds(l, b, r, t, transform=bsrc.transform)
            b_arr = bsrc.read(
                1,
                window=bwin,
                out_shape=(ref_data.shape[0], ref_data.shape[1]),
                boundless=True,
                fill_value=0,
                resampling=Resampling.bilinear,
            )
            reproject(
                source=b_arr,
                destination=dst_stack[idx],
                src_transform=win_tf,
                src_crs=ref_src.crs,
                dst_transform=dst_tf,
                dst_crs=f"EPSG:{utm_epsg}",
                resampling=WarpResampling.bilinear,
            )

    band_labels = [lbl for _, lbl in available_keys]
    with rasterio.open(
        out_file,
        "w",
        driver="GTiff",
        height=dst_h,
        width=dst_w,
        count=len(band_labels),
        dtype=np.uint16,
        crs=f"EPSG:{utm_epsg}",
        transform=dst_tf,
        nodata=0,
        compress="deflate",
    ) as dst:
        dst.write(dst_stack)
        dst.descriptions = tuple(band_labels)

    return {
        "item_id": item.id,
        "collection": collection,
        "acquired_at": item.datetime.isoformat() if item.datetime else props.get("datetime"),
        "cloud_cover": props.get("eo:cloud_cover"),
        "gsd_meters": float(round(abs(dst_tf.a), 3)),
        "band_names": band_labels,
        "utm_epsg": utm_epsg,
        "file_path": str(out_file),
    }
