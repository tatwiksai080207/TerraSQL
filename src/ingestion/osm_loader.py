from __future__ import annotations
from typing import Dict, Any, List
import geopandas as gpd
import osmnx as ox
import requests
import shapely
from shapely.geometry import box, LineString, Polygon, MultiPolygon
from sqlalchemy import text
from db.connection import get_admin_engine
from src.ingestion.validators import flatten_shapely_geometry

# Keep OSMnx timeout fast so we quickly fall back if default server stalls
ox.settings.requests_timeout = 6
ox.settings.overpass_rate_limit = False

DIRECT_OVERPASS_URL = "https://overpass.openstreetmap.fr/api/interpreter"
DEFAULT_USER_AGENT = "TerraSQL/1.0"


def _clean_geometries(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Ensure all geometries in GeoDataFrame are valid, flattened, and non-empty."""
    if gdf.empty:
        return gdf
    gdf = gdf[gdf.geometry.notnull()].copy()
    gdf["geometry"] = gdf["geometry"].apply(flatten_shapely_geometry)
    gdf = gdf[gdf.geometry.notnull()].copy()
    gdf = gdf[~gdf.geometry.is_empty].copy()
    return gdf


def _fetch_overpass_direct(bbox_4326: tuple[float, float, float, float], ql_body: str) -> gpd.GeoDataFrame:
    """Fallback direct Overpass QL query when public default servers are saturated."""
    west, south, east, north = bbox_4326
    bbox_str = f"{south},{west},{north},{east}"
    actual_ql = ql_body.replace("{bbox}", bbox_str)
    query = f"""
    [out:json][timeout:30];
    (
      {actual_ql}
    );
    out body geom;
    """
    try:
        resp = requests.post(
            DIRECT_OVERPASS_URL,
            data={"data": query},
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=25,
        )
        if resp.status_code == 200:
            elements = resp.json().get("elements", [])
            records: List[Dict[str, Any]] = []
            for el in elements:
                geom_pts = el.get("geometry", [])
                if len(geom_pts) >= 2:
                    coords = [(pt["lon"], pt["lat"]) for pt in geom_pts]
                    tags = el.get("tags", {})
                    tags["osmid"] = el.get("id")
                    if coords[0] == coords[-1] and len(coords) >= 4 and ("building" in tags or "natural" in tags):
                        geom = Polygon(coords)
                    else:
                        geom = LineString(coords)
                    tags["geometry"] = geom
                    records.append(tags)
            if records:
                return gpd.GeoDataFrame(records, crs="EPSG:4326")
    except Exception as e:
        print(f"[WARN] Direct Overpass fallback encountered: {e}")
    return gpd.GeoDataFrame()


def ingest_osm_layers(
    aoi_id: str,
    bbox_4326: tuple[float, float, float, float],
    utm_epsg: int,
) -> Dict[str, int]:
    """
    Fetch OpenStreetMap vector layers using OSMnx 2.x API (with direct Overpass mirror fallback)
    and ingest into PostGIS.
    Strictly follows OSMnx 2.x signature: ox.features_from_bbox(bbox=(west, south, east, north), tags=tags).

    bbox_4326: (min_lon, min_lat, max_lon, max_lat) -> (west, south, east, north)
    """
    west, south, east, north = bbox_4326
    aoi_box_4326 = box(west, south, east, north)
    aoi_box_utm = gpd.GeoSeries([aoi_box_4326], crs="EPSG:4326").to_crs(epsg=utm_epsg).iloc[0]

    engine = get_admin_engine()
    errors: List[str] = []
    results: Dict[str, Any] = {"waterways": 0, "roads": 0, "buildings": 0, "errors": errors}

    # 1. WATERWAYS
    try:
        water_tags = {
            "waterway": True,
            "natural": ["water", "wetland"],
        }
        gdf_water = gpd.GeoDataFrame()
        try:
            gdf_water = ox.features_from_bbox(bbox=(west, south, east, north), tags=water_tags)
        except Exception:
            pass

        if gdf_water.empty:
            gdf_water = _fetch_overpass_direct(
                bbox_4326,
                'way["waterway"]({bbox}); way["natural"~"water|wetland"]({bbox});',
            )

        gdf_water = _clean_geometries(gdf_water)
        if not gdf_water.empty:
            gdf_water_utm = gdf_water.to_crs(epsg=utm_epsg)
            gdf_water_4326 = gdf_water.to_crs(epsg=4326)

            records = []
            for idx in range(len(gdf_water)):
                row_utm = gdf_water_utm.iloc[idx]
                row_4326 = gdf_water_4326.iloc[idx]
                
                if not row_utm.geometry.intersects(aoi_box_utm):
                    continue

                w_type_raw = row_utm.get("waterway")
                n_type_raw = row_utm.get("natural")
                w_type = (
                    str(w_type_raw)
                    if (w_type_raw is not None and str(w_type_raw).lower() != "nan")
                    else (
                        str(n_type_raw)
                        if (n_type_raw is not None and str(n_type_raw).lower() != "nan")
                        else "waterway"
                    )
                )
                osm_id = str(row_utm.get("osmid", "")) or str(row_utm.name)
                n_raw = row_utm.get("name")
                name = str(n_raw) if (n_raw is not None and str(n_raw).lower() != "nan") else None

                records.append(
                    {
                        "aoi_id": aoi_id,
                        "osm_id": osm_id[:64] if osm_id else "osm_water",
                        "name": name[:128] if name else None,
                        "waterway_type": w_type[:64] if w_type else "waterway",
                        "wkb_utm": row_utm.geometry.wkb,
                        "wkb_4326": row_4326.geometry.wkb,
                    }
                )

            if records:
                with engine.begin() as conn:
                    conn.execute(
                        text("DELETE FROM osm_waterways WHERE aoi_id = :aoi_id"),
                        {"aoi_id": aoi_id},
                    )
                    insert_stmt = text(
                        """
                        INSERT INTO osm_waterways (aoi_id, osm_id, name, waterway_type, geom_utm, geom_4326)
                        VALUES (:aoi_id, :osm_id, :name, :waterway_type, ST_SetSRID(ST_GeomFromWKB(:wkb_utm), 0), ST_SetSRID(ST_GeomFromWKB(:wkb_4326), 4326))
                        """
                    )
                    conn.execute(insert_stmt, records)
                    results["waterways"] = len(records)
    except Exception as e:
        errors.append(f"waterways: {e}")
        print(f"[WARN] Error fetching OSM waterways for {aoi_id}: {e}", flush=True)

    # 2. ROADS
    try:
        road_tags = {"highway": True}
        gdf_roads = gpd.GeoDataFrame()
        try:
            gdf_roads = ox.features_from_bbox(bbox=(west, south, east, north), tags=road_tags)
        except Exception:
            pass

        if gdf_roads.empty:
            gdf_roads = _fetch_overpass_direct(bbox_4326, 'way["highway"]({bbox});')

        gdf_roads = _clean_geometries(gdf_roads)
        if not gdf_roads.empty:
            gdf_roads_utm = gdf_roads.to_crs(epsg=utm_epsg)
            gdf_roads_4326 = gdf_roads.to_crs(epsg=4326)

            records = []
            for idx in range(len(gdf_roads)):
                row_utm = gdf_roads_utm.iloc[idx]
                row_4326 = gdf_roads_4326.iloc[idx]

                if not row_utm.geometry.intersects(aoi_box_utm):
                    continue

                h_raw = row_utm.get("highway")
                h_type = str(h_raw) if (h_raw is not None and str(h_raw).lower() != "nan") else "road"
                osm_id = str(row_utm.get("osmid", "")) or str(row_utm.name)
                n_raw = row_utm.get("name")
                name = str(n_raw) if (n_raw is not None and str(n_raw).lower() != "nan") else None

                records.append(
                    {
                        "aoi_id": aoi_id,
                        "osm_id": osm_id[:64] if osm_id else "osm_road",
                        "name": name[:128] if name else None,
                        "highway_type": h_type[:64] if h_type else "road",
                        "wkb_utm": row_utm.geometry.wkb,
                        "wkb_4326": row_4326.geometry.wkb,
                    }
                )

            if records:
                with engine.begin() as conn:
                    conn.execute(
                        text("DELETE FROM osm_roads WHERE aoi_id = :aoi_id"),
                        {"aoi_id": aoi_id},
                    )
                    insert_stmt = text(
                        """
                        INSERT INTO osm_roads (aoi_id, osm_id, name, highway_type, geom_utm, geom_4326)
                        VALUES (:aoi_id, :osm_id, :name, :highway_type, ST_SetSRID(ST_GeomFromWKB(:wkb_utm), 0), ST_SetSRID(ST_GeomFromWKB(:wkb_4326), 4326))
                        """
                    )
                    conn.execute(insert_stmt, records)
                    results["roads"] = len(records)
    except Exception as e:
        errors.append(f"roads: {e}")
        print(f"[WARN] Error fetching OSM roads for {aoi_id}: {e}", flush=True)

    # 3. BUILDINGS
    try:
        building_tags = {"building": True}
        gdf_bldgs = gpd.GeoDataFrame()
        try:
            gdf_bldgs = ox.features_from_bbox(bbox=(west, south, east, north), tags=building_tags)
        except Exception:
            pass

        if gdf_bldgs.empty:
            gdf_bldgs = _fetch_overpass_direct(bbox_4326, 'way["building"]({bbox});')

        gdf_bldgs = _clean_geometries(gdf_bldgs)
        if not gdf_bldgs.empty:
            gdf_bldgs_utm = gdf_bldgs.to_crs(epsg=utm_epsg)
            gdf_bldgs_4326 = gdf_bldgs.to_crs(epsg=4326)

            records = []
            for idx in range(len(gdf_bldgs)):
                row_utm = gdf_bldgs_utm.iloc[idx]
                row_4326 = gdf_bldgs_4326.iloc[idx]

                if not row_utm.geometry.intersects(aoi_box_utm):
                    continue

                b_raw = row_utm.get("building")
                b_type = str(b_raw) if (b_raw is not None and str(b_raw).lower() != "nan") else "yes"
                osm_id = str(row_utm.get("osmid", "")) or str(row_utm.name)
                n_raw = row_utm.get("name")
                name = str(n_raw) if (n_raw is not None and str(n_raw).lower() != "nan") else None
                area_sqm = float(row_utm.geometry.area)

                records.append(
                    {
                        "aoi_id": aoi_id,
                        "osm_id": osm_id[:64] if osm_id else "osm_bldg",
                        "name": name[:128] if name else None,
                        "building_type": b_type[:64] if b_type else "building",
                        "area_sqm": area_sqm,
                        "wkb_utm": row_utm.geometry.wkb,
                        "wkb_4326": row_4326.geometry.wkb,
                    }
                )

            if records:
                with engine.begin() as conn:
                    conn.execute(
                        text("DELETE FROM osm_buildings WHERE aoi_id = :aoi_id"),
                        {"aoi_id": aoi_id},
                    )
                    insert_stmt = text(
                        """
                        INSERT INTO osm_buildings (aoi_id, osm_id, name, building_type, area_sqm, geom_utm, geom_4326)
                        VALUES (:aoi_id, :osm_id, :name, :building_type, :area_sqm, ST_SetSRID(ST_GeomFromWKB(:wkb_utm), 0), ST_SetSRID(ST_GeomFromWKB(:wkb_4326), 4326))
                        """
                    )
                    conn.execute(insert_stmt, records)
                    results["buildings"] = len(records)
    except Exception as e:
        errors.append(f"buildings: {e}")
        print(f"[WARN] Error fetching OSM buildings for {aoi_id}: {e}", flush=True)

    return results
