from __future__ import annotations

import json
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import geopandas as gpd
import rasterio
from pyproj import Geod
from rasterio.warp import transform_bounds
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
    box,
    mapping,
    shape,
)
from shapely.validation import make_valid

from src.config import settings

logger = logging.getLogger(__name__)

_WGS84_GEOD = Geod(ellps="WGS84")
MAX_ARCHIVE_FILES = 150
SUPPORTED_RASTER_EXTS = {".tif", ".tiff", ".geotiff"}
SUPPORTED_VECTOR_EXTS = {".geojson", ".json", ".gpkg", ".kml", ".zip"}


class UploadValidationError(ValueError):
    """Raised when an uploaded geographical file or AOI geometry fails validation."""


def geodesic_area_sqkm(bbox_4326: Tuple[float, float, float, float]) -> float:
    """Compute accurate geodesic area in km^2 for a WGS84 bounding box."""
    poly = box(*bbox_4326)
    area_sqm, _ = _WGS84_GEOD.geometry_area_perimeter(poly)
    return round(abs(area_sqm) / 1_000_000.0, 4)


def geojson_geodesic_area_sqkm(geometry: Dict[str, Any]) -> float:
    """Compute geodesic area in km^2 for a GeoJSON Polygon or MultiPolygon."""
    geom = shape(geometry)
    if geom.is_empty:
        return 0.0
    area_sqm, _ = _WGS84_GEOD.geometry_area_perimeter(geom)
    return round(abs(area_sqm) / 1_000_000.0, 4)


def validate_aoi_bbox(
    bbox_4326: Iterable[float],
    max_area_sqkm: Optional[float] = None,
) -> Tuple[Tuple[float, float, float, float], float]:
    """Validate WGS84 bounding box coordinates and area quota."""
    coords = [float(v) for v in bbox_4326]
    if len(coords) != 4:
        raise UploadValidationError("Bounding box must contain exactly 4 coordinates: [min_lon, min_lat, max_lon, max_lat].")
    min_lon, min_lat, max_lon, max_lat = coords
    if not (-180.0 <= min_lon < max_lon <= 180.0):
        raise UploadValidationError(f"Invalid longitude range: [{min_lon}, {max_lon}].")
    if not (-90.0 <= min_lat < max_lat <= 90.0):
        raise UploadValidationError(f"Invalid latitude range: [{min_lat}, {max_lat}].")

    limit = max_area_sqkm if max_area_sqkm is not None else settings.MAX_AOI_AREA_SQKM
    area_sqkm = geodesic_area_sqkm((min_lon, min_lat, max_lon, max_lat))
    if area_sqkm <= 0:
        raise UploadValidationError("AOI area must be positive.")
    if area_sqkm > limit:
        raise UploadValidationError(
            f"AOI area ({area_sqkm:.2f} km^2) exceeds maximum permitted limit ({limit:.2f} km^2)."
        )
    return (min_lon, min_lat, max_lon, max_lat), area_sqkm


def flatten_shapely_geometry(geom: Any) -> Any:
    """Repair invalid geometries and flatten GeometryCollection into homogeneous geometry."""
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    if geom.is_empty:
        return None

    if not isinstance(geom, GeometryCollection):
        return geom

    polys: List[Polygon] = []
    lines: List[LineString] = []
    points: List[Point] = []
    for part in geom.geoms:
        if part.is_empty:
            continue
        if isinstance(part, Polygon):
            polys.append(part)
        elif isinstance(part, MultiPolygon):
            polys.extend(list(part.geoms))
        elif isinstance(part, LineString):
            lines.append(part)
        elif isinstance(part, MultiLineString):
            lines.extend(list(part.geoms))
        elif isinstance(part, Point):
            points.append(part)
        elif isinstance(part, MultiPoint):
            points.extend(list(part.geoms))
        elif isinstance(part, GeometryCollection):
            nested = flatten_shapely_geometry(part)
            if isinstance(nested, Polygon):
                polys.append(nested)
            elif isinstance(nested, MultiPolygon):
                polys.extend(list(nested.geoms))
            elif isinstance(nested, LineString):
                lines.append(nested)
            elif isinstance(nested, MultiLineString):
                lines.extend(list(nested.geoms))
            elif isinstance(nested, Point):
                points.append(nested)
            elif isinstance(nested, MultiPoint):
                points.extend(list(nested.geoms))

    if polys:
        return polys[0] if len(polys) == 1 else MultiPolygon(polys)
    if lines:
        return lines[0] if len(lines) == 1 else MultiLineString(lines)
    if points:
        return points[0] if len(points) == 1 else MultiPoint(points)
    return None


def safe_extract_zip(
    zip_path: Path,
    dest_dir: Path,
    max_total_bytes: Optional[int] = None,
) -> List[Path]:
    """Safely extract a ZIP archive preventing Zip-Slip traversal, symlinks, and zip bombs."""
    zip_path = Path(zip_path)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    byte_cap = max_total_bytes if max_total_bytes is not None else int(settings.MAX_UPLOAD_MB * 5 * 1024 * 1024)

    extracted: List[Path] = []
    total_size = 0

    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile as exc:
        raise UploadValidationError(f"Uploaded ZIP archive is corrupt: {exc}") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_FILES:
            raise UploadValidationError(
                f"Archive contains {len(infos)} entries, exceeding limit of {MAX_ARCHIVE_FILES}."
            )

        for info in infos:
            member_name = info.filename.replace("\\", "/")
            if not member_name or member_name.endswith("/"):
                continue

            # Reject POSIX symlink entries (mode S_IFLNK = 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise UploadValidationError(f"Symbolic links are not allowed in uploaded archives: {member_name}")

            rel = Path(member_name)
            if rel.is_absolute() or ".." in rel.parts:
                raise UploadValidationError(f"Unsafe path detected inside ZIP archive: {member_name}")

            target = (dest_resolved / rel).resolve()
            try:
                target.relative_to(dest_resolved)
            except ValueError as exc:
                raise UploadValidationError(f"Archive member escapes extraction directory: {member_name}") from exc

            total_size += max(info.file_size, 0)
            if total_size > byte_cap:
                raise UploadValidationError(
                    f"Uncompressed archive size exceeds limit of {byte_cap // (1024 * 1024)} MB."
                )

            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > byte_cap:
                        dst.close()
                        target.unlink(missing_ok=True)
                        raise UploadValidationError(
                            f"Actual uncompressed archive stream exceeds limit of {byte_cap // (1024 * 1024)} MB."
                        )
                    dst.write(chunk)
            extracted.append(target)

    return extracted


def validate_geotiff_upload(
    file_path: Path,
    max_bytes: Optional[int] = None,
    enforce_aoi_quota: bool = True,
) -> Dict[str, Any]:
    """Validate an uploaded GeoTIFF raster and extract WGS84 bounds and metadata."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise UploadValidationError(f"Raster file not found: {path}")

    if path.suffix.lower() not in SUPPORTED_RASTER_EXTS:
        raise UploadValidationError(f"Unsupported raster extension '{path.suffix}'. Expected GeoTIFF (.tif/.tiff).")

    size_bytes = path.stat().st_size
    limit_bytes = max_bytes if max_bytes is not None else int(settings.MAX_UPLOAD_MB * 1024 * 1024)
    if size_bytes <= 0:
        raise UploadValidationError("Uploaded GeoTIFF file is empty.")
    if size_bytes > limit_bytes:
        raise UploadValidationError(
            f"GeoTIFF size ({size_bytes / (1024 * 1024):.1f} MB) exceeds limit ({settings.MAX_UPLOAD_MB} MB)."
        )

    try:
        with rasterio.open(path) as src:
            if src.crs is None:
                raise UploadValidationError("GeoTIFF is missing an embedded CRS / spatial reference.")
            if src.width <= 0 or src.height <= 0 or src.count <= 0:
                raise UploadValidationError("GeoTIFF has invalid dimensions or zero bands.")

            left, bottom, right, top = src.bounds
            bbox_4326 = transform_bounds(src.crs, "EPSG:4326", left, bottom, right, top, densify_pts=21)
            validated_bbox, area_sqkm = validate_aoi_bbox(
                bbox_4326,
                max_area_sqkm=settings.MAX_AOI_AREA_SQKM if enforce_aoi_quota else 100000.0,
            )

            # Compute true horizontal GSD in meters using WGS84 geodesic across raster center
            min_lon, min_lat, max_lon, max_lat = validated_bbox
            mid_lat = (min_lat + max_lat) / 2.0
            _, _, width_m = _WGS84_GEOD.inv(min_lon, mid_lat, max_lon, mid_lat)
            gsd_m = round(abs(width_m) / float(src.width), 4)

            crs_epsg = src.crs.to_epsg()
            return {
                "width": int(src.width),
                "height": int(src.height),
                "band_count": int(src.count),
                "dtypes": [str(dt) for dt in src.dtypes],
                "nodata": src.nodata,
                "crs_wkt": src.crs.to_string(),
                "epsg": int(crs_epsg) if crs_epsg else None,
                "bbox_4326": list(validated_bbox),
                "area_sqkm": area_sqkm,
                "resolution_m": gsd_m,
                "is_multispectral": int(src.count) >= 4,
                "file_size_bytes": int(size_bytes),
            }
    except UploadValidationError:
        raise
    except Exception as exc:
        raise UploadValidationError(f"Failed to read GeoTIFF raster: {exc}") from exc


def validate_vector_upload(
    file_path: Path,
    max_bytes: Optional[int] = None,
) -> Dict[str, Any]:
    """Validate GeoJSON, KML, GeoPackage, or zipped Shapefile and normalize to EPSG:4326 GeoJSON."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise UploadValidationError(f"Vector file not found: {path}")

    ext = path.suffix.lower()
    if ext not in SUPPORTED_VECTOR_EXTS:
        raise UploadValidationError(
            f"Unsupported vector format '{ext}'. Supported: GeoJSON, KML, GeoPackage (.gpkg), Shapefile (.zip)."
        )

    size_bytes = path.stat().st_size
    limit_bytes = max_bytes if max_bytes is not None else int(settings.MAX_UPLOAD_MB * 1024 * 1024)
    if size_bytes <= 0 or size_bytes > limit_bytes:
        raise UploadValidationError(f"Vector upload size invalid ({size_bytes} bytes; max {settings.MAX_UPLOAD_MB} MB).")

    with tempfile.TemporaryDirectory(prefix="terrasql_vec_") as tmp_dir:
        target_path = path
        if ext == ".zip":
            extracted = safe_extract_zip(path, Path(tmp_dir))
            shp_files = [p for p in extracted if p.suffix.lower() == ".shp"]
            if not shp_files:
                raise UploadValidationError("ZIP archive does not contain a .shp shapefile.")
            shp = shp_files[0]
            stem = shp.with_suffix("")
            for required_ext in (".shx", ".dbf"):
                if not Path(f"{stem}{required_ext}").exists():
                    raise UploadValidationError(
                        f"Shapefile archive is missing required companion file '{shp.stem}{required_ext}'."
                    )
            target_path = shp

        try:
            gdf = gpd.read_file(target_path)
        except Exception as exc:
            raise UploadValidationError(f"Could not parse vector dataset: {exc}") from exc

        if gdf.empty:
            raise UploadValidationError("Uploaded vector dataset contains zero features.")

        if gdf.crs is None:
            gdf = gdf.set_crs("EPSG:4326", allow_override=True)
        elif str(gdf.crs).upper() not in ("EPSG:4326", "OGC:CRS84"):
            gdf = gdf.to_crs("EPSG:4326")

        features: List[Dict[str, Any]] = []
        geom_types: set[str] = set()
        for idx, row in gdf.iterrows():
            cleaned = flatten_shapely_geometry(row.geometry)
            if cleaned is None or cleaned.is_empty:
                continue
            geom_types.add(cleaned.geom_type)
            props: Dict[str, Any] = {}
            for col in gdf.columns:
                if col == gdf.geometry.name:
                    continue
                val = row[col]
                if hasattr(val, "item"):
                    val = val.item()
                if val is not None and not isinstance(val, (str, int, float, bool)):
                    val = str(val)
                props[str(col)] = val
            features.append({
                "type": "Feature",
                "id": str(idx),
                "geometry": mapping(cleaned),
                "properties": props,
            })

        if not features:
            raise UploadValidationError("Uploaded vector dataset has no valid non-empty geometries.")

        fc = {"type": "FeatureCollection", "features": features}
        bounds = gdf.total_bounds
        bbox = [float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3])]

        return {
            "feature_collection": fc,
            "feature_count": len(features),
            "geometry_types": sorted(geom_types),
            "bbox_4326": bbox,
        }


def parse_aoi_polygon_geojson(geojson_obj: Dict[str, Any]) -> Tuple[Dict[str, Any], Tuple[float, float, float, float], float]:
    """Validate a GeoJSON Polygon/MultiPolygon or Feature as an AOI boundary and return normalized geometry, bbox, and km^2 area."""
    if not isinstance(geojson_obj, dict):
        raise UploadValidationError("AOI geometry must be a JSON object.")

    gtype = geojson_obj.get("type")
    if gtype == "Feature":
        geom_dict = geojson_obj.get("geometry")
    elif gtype == "FeatureCollection":
        feats = geojson_obj.get("features") or []
        if not feats:
            raise UploadValidationError("FeatureCollection contains no AOI boundary feature.")
        geom_dict = feats[0].get("geometry")
    else:
        geom_dict = geojson_obj

    if not geom_dict:
        raise UploadValidationError("Missing GeoJSON geometry for AOI.")

    geom = flatten_shapely_geometry(shape(geom_dict))
    if geom is None or geom.geom_type not in ("Polygon", "MultiPolygon"):
        raise UploadValidationError("AOI boundary must be a valid Polygon or MultiPolygon.")

    min_lon, min_lat, max_lon, max_lat = geom.bounds
    validate_aoi_bbox((min_lon, min_lat, max_lon, max_lat))
    area_sqkm = geojson_geodesic_area_sqkm(mapping(geom))
    if area_sqkm > settings.MAX_AOI_AREA_SQKM:
        raise UploadValidationError(
            f"AOI polygon area ({area_sqkm:.2f} km^2) exceeds maximum allowed ({settings.MAX_AOI_AREA_SQKM:.2f} km^2)."
        )
    return mapping(geom), (min_lon, min_lat, max_lon, max_lat), area_sqkm
