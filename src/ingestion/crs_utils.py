from __future__ import annotations
import math
from pyproj import CRS, Transformer
import shapely.ops
from shapely.geometry.base import BaseGeometry


def get_utm_epsg(lon: float, lat: float) -> int:
    """
    Calculate the standard EPSG code for the UTM zone containing the given coordinates.
    Formula: zone = floor((lon + 180) / 6) + 1
    EPSG = 32600 + zone (Northern Hemisphere) or 32700 + zone (Southern Hemisphere).
    """
    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    if zone < 1:
        zone = 1
    elif zone > 60:
        zone = 60
    return (32600 + zone) if lat >= 0 else (32700 + zone)


def get_transformer(from_epsg: int, to_epsg: int) -> Transformer:
    """Return a pyproj Transformer with always_xy=True for longitude, latitude coordinate order."""
    return Transformer.from_crs(
        CRS.from_epsg(from_epsg),
        CRS.from_epsg(to_epsg),
        always_xy=True,
    )


def reproject_geometry(geom: BaseGeometry, from_epsg: int, to_epsg: int) -> BaseGeometry:
    """Reproject a Shapely geometry from one EPSG code to another."""
    if from_epsg == to_epsg:
        return geom
    transformer = get_transformer(from_epsg, to_epsg)
    return shapely.ops.transform(transformer.transform, geom)


def calculate_area_sqm(geom: BaseGeometry, current_epsg: int, lon: float | None = None, lat: float | None = None) -> float:
    """
    Calculate area in square meters. If current_epsg is geographic (e.g. 4326),
    reprojects to local UTM before computing area.
    """
    if current_epsg == 4326:
        if lon is None or lat is None:
            centroid = geom.centroid
            lon, lat = centroid.x, centroid.y
        utm_epsg = get_utm_epsg(lon, lat)
        projected = reproject_geometry(geom, 4326, utm_epsg)
        return float(projected.area)
    return float(geom.area)
