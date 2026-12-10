from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
import re
from uuid import uuid4

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform

from src.ingestion.crs_utils import get_utm_epsg


class SpectralBandError(ValueError):
    """Raised when required spectral bands are missing (e.g. NDVI requested on RGB imagery)."""


def infer_band_map(raster_path: Path | str, band_names: Optional[List[str]] = None) -> Dict[str, int]:
    """Identify 1-based band indices for spectral channels without guessing missing infrared bands."""
    with rasterio.open(raster_path) as src:
        descriptions = list(src.descriptions or [])
        count = int(src.count)
        colors = [color.name for color in src.colorinterp]

    bmap: Dict[str, int] = {}
    patterns = {
        "swir1": r"\b(?:swir\s*1|b11)\b",
        "nir": r"\b(?:nir|near[- ]infrared|b0?8)\b",
        "red": r"\b(?:red|b0?4)\b",
        "green": r"\b(?:green|b0?3)\b",
        "blue": r"\b(?:blue|b0?2)\b",
    }
    for idx in range(count):
        if colors[idx] == "alpha":
            continue
        metadata = band_names[idx] if band_names and idx < len(band_names) else ""
        labels = (descriptions[idx], metadata, colors[idx])
        for label in labels:
            match = next((name for name, pattern in patterns.items() if re.search(pattern, label or "", re.I)), None)
            if match:
                bmap.setdefault(match, idx + 1)
                break
    if not bmap and count == 3:
        return {"red": 1, "green": 2, "blue": 3}
    return bmap


def list_supported_indices(bmap: Dict[str, int]) -> List[str]:
    supported: List[str] = []
    if "nir" in bmap and "red" in bmap:
        supported.append("NDVI")
    if "green" in bmap and "nir" in bmap:
        supported.append("NDWI")
    if "swir1" in bmap and "nir" in bmap:
        supported.append("NDBI")
    return supported


def _load_masked_band(src: Any, band_idx: int) -> np.ma.MaskedArray:
    return np.ma.masked_invalid(src.read(band_idx, masked=True).astype(np.float32))


def compute_spectral_index(
    raster_path: Path | str,
    index_name: str,
    output_dir: Path,
    band_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Compute NDVI, NDWI, or NDBI cleanly, failing loudly when required IR/SWIR bands are absent."""
    idx_upper = (index_name or "").strip().upper()
    bmap = infer_band_map(raster_path, band_names=band_names)

    reqs = {
        "NDVI": ("nir", "red", "(NIR - Red) / (NIR + Red)", "RdYlGn"),
        "NDWI": ("green", "nir", "(Green - NIR) / (Green + NIR)", "PuBu"),
        "NDBI": ("swir1", "nir", "(SWIR1 - NIR) / (SWIR1 + NIR)", "YlOrRd"),
    }
    if idx_upper not in reqs:
        raise SpectralBandError(f"Unsupported spectral index '{index_name}'. Supported: {sorted(reqs.keys())}")

    b1_name, b2_name, formula, cmap = reqs[idx_upper]
    if b1_name not in bmap or b2_name not in bmap:
        raise SpectralBandError(
            f"Cannot compute scientific {idx_upper}: imagery lacks '{b1_name.upper()}' or '{b2_name.upper()}' spectral band. "
            f"Detected bands: {sorted(bmap.keys())}. Optical RGB imagery cannot produce valid multispectral {idx_upper}."
        )

    with rasterio.open(raster_path) as src:
        band1 = _load_masked_band(src, bmap[b1_name])
        band2 = _load_masked_band(src, bmap[b2_name])
        profile = src.profile.copy()

    denom = band1 + band2
    valid = (~band1.mask) & (~band2.mask) & (np.abs(denom.data) > 1e-6)
    index_arr = np.full(band1.shape, np.nan, dtype=np.float32)
    index_arr[valid] = (band1.data[valid] - band2.data[valid]) / denom.data[valid]
    index_arr = np.clip(index_arr, -1.0, 1.0)

    valid_vals = index_arr[np.isfinite(index_arr)]
    if valid_vals.size == 0:
        raise SpectralBandError(f"All pixels masked or zeroed when computing {idx_upper}.")

    output_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(raster_path).stem
    tif_out = output_dir / f"{stem}_{idx_upper}.tif"
    png_out = output_dir / f"{stem}_{idx_upper}.png"

    profile.update(dtype=rasterio.float32, count=1, nodata=float("nan"), compress="deflate")
    with rasterio.open(tif_out, "w", **profile) as dst:
        dst.write(index_arr, 1)

    fig, ax = plt.subplots(figsize=(6, 5), dpi=150)
    im = ax.imshow(index_arr, cmap=cmap, vmin=-1.0, vmax=1.0)
    ax.set_title(f"{idx_upper} ({formula})")
    ax.axis("off")
    plt.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    fig.savefig(png_out, bbox_inches="tight", dpi=150)
    plt.close(fig)

    positive_pct = round(float(np.mean(valid_vals > 0.2) * 100.0), 2)
    return {
        "index": idx_upper,
        "formula": formula,
        "stats": {
            "min": round(float(np.min(valid_vals)), 4),
            "max": round(float(np.max(valid_vals)), 4),
            "mean": round(float(np.mean(valid_vals)), 4),
            "median": round(float(np.median(valid_vals)), 4),
            "std": round(float(np.std(valid_vals)), 4),
            "high_index_pct_gt_0_2": positive_pct,
            "valid_pixel_count": int(valid_vals.size),
        },
        "geotiff_path": str(tif_out),
        "preview_png_path": str(png_out),
    }


def compute_imagery_change_detection(
    before_path: Path | str,
    after_path: Path | str,
    mode: str,
    output_dir: Path,
    before_bands: Optional[List[str]] = None,
    after_bands: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Align two multi-date GeoTIFF scenes onto identical CRS & pixel grid and compute spectral change."""
    m = (mode or "vegetation_change").strip().lower()
    bmap_before = infer_band_map(before_path, band_names=before_bands)
    bmap_after = infer_band_map(after_path, band_names=after_bands)

    required_pairs = {
        "vegetation_change": (("nir", "red"), "Delta NDVI"),
        "water_change": (("green", "nir"), "Delta NDWI"),
        "built_change": (("swir1", "nir"), "Delta NDBI"),
        "rgb_radiometric": (("red", "green", "blue"), "Mean RGB Radiometric Delta"),
    }
    if m not in required_pairs:
        raise SpectralBandError(f"Unsupported change detection mode '{mode}'.")

    bands, label = required_pairs[m]
    if not set(bands) <= bmap_before.keys() or not set(bands) <= bmap_after.keys():
        raise SpectralBandError(f"Change detection mode '{m}' requires {', '.join(bands).upper()} in both scenes.")

    with rasterio.open(before_path) as src_b, rasterio.open(after_path) as src_a:
        dst_crs = src_b.crs
        dst_tf = src_b.transform
        dst_h, dst_w = src_b.height, src_b.width
        if not dst_crs or not src_a.crs:
            raise SpectralBandError("Both rasters must declare a CRS.")
        if dst_crs.is_geographic:
            x, y = src_b.xy(src_b.height // 2, src_b.width // 2)
            lon, lat = transform(dst_crs, "EPSG:4326", [x], [y])
            dst_crs = rasterio.crs.CRS.from_epsg(get_utm_epsg(lon[0], lat[0]))
            dst_tf, dst_w, dst_h = calculate_default_transform(
                src_b.crs, dst_crs, src_b.width, src_b.height, *src_b.bounds
            )
        if not dst_crs.is_projected:
            raise SpectralBandError("Change area requires a projected raster grid.")
        meters_per_unit = dst_crs.linear_units_factor[1]
        px_area_sqm = abs(dst_tf.determinant) * meters_per_unit**2

        def read_metric(src: Any, band_map: Dict[str, int]) -> np.ndarray:
            aligned = []
            for band in bands:
                values = _load_masked_band(src, band_map[band]).filled(np.nan)
                if src.crs != dst_crs or src.transform != dst_tf or values.shape != (dst_h, dst_w):
                    warped = np.full((dst_h, dst_w), np.nan, dtype=np.float32)
                    reproject(
                        values, warped, src_transform=src.transform, src_crs=src.crs,
                        dst_transform=dst_tf, dst_crs=dst_crs, src_nodata=np.nan,
                        dst_nodata=np.nan, resampling=Resampling.bilinear,
                    )
                    values = warped
                aligned.append(values)
            if m == "rgb_radiometric":
                return np.mean(aligned, axis=0)
            first, second = aligned
            denominator = first + second
            valid = np.isfinite(denominator) & (np.abs(denominator) > 1e-6)
            result = np.full((dst_h, dst_w), np.nan, dtype=np.float32)
            np.divide(first - second, denominator, out=result, where=valid)
            return np.clip(result, -1.0, 1.0)

        before_metric = read_metric(src_b, bmap_before)
        after_metric = read_metric(src_a, bmap_after)

    delta = after_metric - before_metric
    valid_mask = np.isfinite(delta)
    valid_vals = delta[valid_mask]
    if valid_vals.size == 0:
        raise SpectralBandError("Aligned before/after scenes have zero overlapping valid pixels.")

    thr = 25.0 if m == "rgb_radiometric" else 0.15
    gain_px = int(np.sum(valid_vals > thr))
    loss_px = int(np.sum(valid_vals < -thr))
    total_px = int(valid_vals.size)

    output_dir.mkdir(parents=True, exist_ok=True)
    png_out = output_dir / f"change_{m}_{uuid4().hex}.png"
    vmax = 100.0 if m == "rgb_radiometric" else 0.8
    fig, ax = plt.subplots(figsize=(6, 5), dpi=150)
    im = ax.imshow(delta, cmap="coolwarm_r" if m == "vegetation_change" else "RdBu", vmin=-vmax, vmax=vmax)
    ax.set_title(f"{label} (After - Before)")
    ax.axis("off")
    plt.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    fig.savefig(png_out, bbox_inches="tight", dpi=150)
    plt.close(fig)

    return {
        "mode": m,
        "metric": label,
        "gain_pct": round((gain_px / total_px) * 100.0, 2),
        "loss_pct": round((loss_px / total_px) * 100.0, 2),
        "gain_area_sqm": round(gain_px * px_area_sqm, 1),
        "loss_area_sqm": round(loss_px * px_area_sqm, 1),
        "mean_delta": round(float(np.mean(valid_vals)), 4),
        "aligned_grid_shape": [dst_h, dst_w],
        "preview_png_path": str(png_out),
    }
