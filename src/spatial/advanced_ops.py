from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import networkx as nx
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.mask import mask as rio_mask
from rasterio.vrt import WarpedVRT
from shapely.geometry import LineString, Point, Polygon, mapping, shape
from shapely.ops import transform as shp_transform
from sqlalchemy import text

from db.connection import get_admin_engine
from src.spatial.vector_ops import (
    SpatialAnalysisValidationError,
    save_analysis_layer,
)


def _check_dem_available(aoi_id: str) -> Path:
    """Strictly verify a real single-band elevation / DEM GeoTIFF exists; never fake terrain from RGB imagery."""
    eng = get_admin_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT file_path, metadata_json, collection_name
                FROM imagery_assets
                WHERE aoi_id = :aoi
                  AND (collection_name ILIKE '%dem%' OR collection_name ILIKE '%srtm%' OR metadata_json->>'is_dem' = 'true')
                ORDER BY created_at DESC LIMIT 1;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()
    if row and Path(row.file_path).is_file():
        return Path(row.file_path)

    raise SpatialAnalysisValidationError(
        f"Operation requires a digital elevation model (DEM) raster for AOI '{aoi_id}'. "
        "The current AOI imagery contains only optical RGB/spectral bands without terrain height values."
    )


def _build_road_graph(aoi_id: str, utm_epsg: int) -> nx.Graph:
    """Construct a real routable metric graph from osm_roads geometries in PostGIS."""
    eng = get_admin_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, name, highway_type, ST_AsGeoJSON(geom_utm) AS geojson_utm
                FROM osm_roads
                WHERE aoi_id = :aoi;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

    if not rows:
        raise SpatialAnalysisValidationError(
            f"Network analysis requires a routable osm_roads layer for AOI '{aoi_id}', but 0 road segments were found."
        )

    G = nx.Graph()
    for r in rows:
        if not r.geojson_utm:
            continue
        geom = shape(json.loads(r.geojson_utm))
        lines = [geom] if geom.geom_type == "LineString" else list(getattr(geom, "geoms", []))
        for ln in lines:
            coords = list(ln.coords)
            for i in range(len(coords) - 1):
                p1 = (round(coords[i][0], 1), round(coords[i][1], 1))
                p2 = (round(coords[i + 1][0], 1), round(coords[i + 1][1], 1))
                if p1 == p2:
                    continue
                dist = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                G.add_edge(p1, p2, weight=dist, road_id=r.id, name=r.name or r.highway_type)

    if G.number_of_edges() == 0:
        raise SpatialAnalysisValidationError(f"Road geometries for AOI '{aoi_id}' produced an empty network graph.")
    return G


def run_advanced_spatial_operation(
    aoi_id: str,
    operation: str,
    params: Optional[Dict[str, Any]] = None,
    save_as_layer: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute DEM terrain analysis, zonal statistics, road network routing, and suitability modeling."""
    op = (operation or "").strip().lower()
    p = params or {}
    eng = get_admin_engine()

    with eng.connect() as conn:
        aoi_row = conn.execute(
            text("SELECT aoi_id, utm_epsg, raster_path, project_id, ST_AsGeoJSON(bbox_4326) AS bbox_gj FROM aois WHERE aoi_id = :aoi;"),
            {"aoi": aoi_id},
        ).fetchone()
    if not aoi_row:
        raise SpatialAnalysisValidationError(f"AOI '{aoi_id}' not found.")

    utm_epsg = int(aoi_row.utm_epsg)
    project_id = aoi_row.project_id or "proj_terrasql_demo"
    tf_to_4326 = Transformer.from_crs(f"EPSG:{utm_epsg}", "EPSG:4326", always_xy=True)
    tf_to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{utm_epsg}", always_xy=True)

    # 1. DEM Terrain Operations (Slope, Aspect, Viewshed, Line of Sight)
    if op in ("terrain_slope", "terrain_aspect", "viewshed", "line_of_sight"):
        dem_path = _check_dem_available(aoi_id)
        with rasterio.open(dem_path) as src:
            if src.count != 1 or not src.crs or min(src.height, src.width) < 2:
                raise SpatialAnalysisValidationError("Terrain analysis requires a georeferenced single-band DEM with at least two rows and columns.")
            with WarpedVRT(src, crs=f"EPSG:{utm_epsg}", dtype="float32", nodata=np.nan) as grid:
                dem = grid.read(1, masked=True).filled(np.nan)
                transform = grid.transform
                px = abs(transform.a)
                py = abs(transform.e)
        if min(dem.shape) < 2 or not np.isfinite(dem).any() or not px or not py:
            raise SpatialAnalysisValidationError("DEM has insufficient valid elevation data.")

        if op == "terrain_slope":
            dy, dx = np.gradient(dem, py, px)
            slope_deg = np.degrees(np.arctan(np.hypot(dx, dy)))
            if not np.isfinite(slope_deg).any():
                raise SpatialAnalysisValidationError("DEM has insufficient neighboring elevations to compute slope.")
            stats = {
                "min_slope_deg": round(float(np.nanmin(slope_deg)), 2),
                "mean_slope_deg": round(float(np.nanmean(slope_deg)), 2),
                "max_slope_deg": round(float(np.nanmax(slope_deg)), 2),
                "dem_file": dem_path.name,
            }
            return {"operation": op, "aoi_id": aoi_id, "utm_epsg": utm_epsg, "rows": [stats], "geojson": {"type": "FeatureCollection", "features": []}}

        if op == "terrain_aspect":
            dy, dx = np.gradient(dem, py, px)
            aspect_deg = np.arctan2(-dx, dy)
            aspect_deg[(dx == 0) & (dy == 0)] = np.nan
            valid_aspects = aspect_deg[np.isfinite(aspect_deg)]
            mean_aspect = None
            if valid_aspects.size:
                north = float(np.cos(valid_aspects).mean())
                east = float(np.sin(valid_aspects).mean())
                if math.hypot(north, east) > 1e-6:
                    mean_aspect = round(math.degrees(math.atan2(east, north)) % 360.0, 2) % 360.0
            stats = {
                "mean_aspect_deg": mean_aspect,
                "min_elev_m": round(float(np.nanmin(dem)), 2),
                "max_elev_m": round(float(np.nanmax(dem)), 2),
                "dem_file": dem_path.name,
            }
            return {"operation": op, "aoi_id": aoi_id, "utm_epsg": utm_epsg, "rows": [stats], "geojson": {"type": "FeatureCollection", "features": []}}

        # Ray-traced Line-of-Sight / Radial Viewshed using true DEM values
        try:
            obs_lon = float(p["observer_lon"])
            obs_lat = float(p["observer_lat"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SpatialAnalysisValidationError(
                "Terrain visibility analysis requires valid numeric 'observer_lon' and 'observer_lat' parameters."
            ) from exc
        if not (math.isfinite(obs_lon) and math.isfinite(obs_lat)):
            raise SpatialAnalysisValidationError("Observer coordinates must be finite numbers.")
        ox, oy = tf_to_utm.transform(obs_lon, obs_lat)
        inv = ~transform
        oc, orow = inv * (ox, oy)
        oc_i, orow_i = math.floor(oc), math.floor(orow)
        if not (0 <= orow_i < dem.shape[0] and 0 <= oc_i < dem.shape[1]):
            raise SpatialAnalysisValidationError("Observer coordinates fall outside DEM raster extent.")
        if not np.isfinite(dem[orow_i, oc_i]):
            raise SpatialAnalysisValidationError("Observer coordinates fall on a DEM cell without elevation data.")
        obs_z = float(dem[orow_i, oc_i]) + float(p.get("observer_height_m", 2.0))

        if op == "line_of_sight":
            try:
                tgt_lon = float(p["target_lon"])
                tgt_lat = float(p["target_lat"])
            except (KeyError, TypeError, ValueError) as exc:
                raise SpatialAnalysisValidationError(
                    "Line of sight requires valid numeric 'target_lon' and 'target_lat' parameters."
                ) from exc
            if not (math.isfinite(tgt_lon) and math.isfinite(tgt_lat)):
                raise SpatialAnalysisValidationError("Target coordinates must be finite numbers.")
            tx, ty = tf_to_utm.transform(tgt_lon, tgt_lat)
            tc, trow = inv * (tx, ty)
            if not (0 <= trow < dem.shape[0] and 0 <= tc < dem.shape[1]):
                raise SpatialAnalysisValidationError("Target coordinates fall outside DEM raster extent.")
            target_cell = (math.floor(trow), math.floor(tc))
            target_elevation = float(dem[target_cell]) + float(p.get("target_height_m", 0.0))
            if not math.isfinite(target_elevation):
                raise SpatialAnalysisValidationError("Target coordinates fall on a DEM cell without elevation data.")
            steps = max(1, math.ceil(2 * max(abs(tc - oc), abs(trow - orow))))
            blocking_pt = None
            for k in range(1, steps):
                frac = k / steps
                cc = math.floor(oc + (tc - oc) * frac)
                rr = math.floor(orow + (trow - orow) * frac)
                if (rr, cc) in ((orow_i, oc_i), target_cell):
                    continue
                elevation = float(dem[rr, cc])
                if not math.isfinite(elevation):
                    raise SpatialAnalysisValidationError("Line of sight crosses a DEM cell without elevation data.")
                if elevation > obs_z + frac * (target_elevation - obs_z):
                    bx, by = transform * (cc + 0.5, rr + 0.5)
                    blocking_pt = tf_to_4326.transform(bx, by)
                    break
            line_feat = {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[obs_lon, obs_lat], [tgt_lon, tgt_lat]]},
                "properties": {"visible": blocking_pt is None, "observer_elev_m": round(obs_z, 2), "blocked_near": blocking_pt},
            }
            return {
                "operation": op,
                "aoi_id": aoi_id,
                "utm_epsg": utm_epsg,
                "rows": [line_feat["properties"]],
                "geojson": {"type": "FeatureCollection", "features": [line_feat]},
            }

        # Viewshed sector rays
        radius_m = max(50.0, min(float(p.get("radius_meters", 500.0)), 5000.0))
        vis_poly_pts = []
        ray_steps = max(30, min(120, int(radius_m / max(px, 1.0))))
        for deg in range(0, 360, 5):
            rad = math.radians(deg)
            max_angle = -1e9
            last_vis = (ox, oy)
            for d in np.linspace(px, radius_m, ray_steps):
                px_x = ox + math.cos(rad) * d
                px_y = oy + math.sin(rad) * d
                cc, rr = inv * (px_x, px_y)
                ci, ri = math.floor(cc), math.floor(rr)
                if not (0 <= ri < dem.shape[0] and 0 <= ci < dem.shape[1]):
                    break
                if not np.isfinite(dem[ri, ci]):
                    break
                ang = (float(dem[ri, ci]) - obs_z) / float(d)
                if ang >= max_angle:
                    max_angle = ang
                    last_vis = (px_x, px_y)
            vis_poly_pts.append(last_vis)
        if len(vis_poly_pts) >= 3:
            vis_utm = Polygon(vis_poly_pts)
            vis_4326 = shp_transform(tf_to_4326.transform, vis_utm)
            feats = [{"type": "Feature", "geometry": mapping(vis_4326), "properties": {"observer_elev_m": round(obs_z, 2), "area_sqm": round(float(vis_utm.area), 2)}}]
            saved_id = save_analysis_layer(aoi_id, save_as_layer, op, utm_epsg, feats, "#f59e0b", project_id, user_id) if save_as_layer else None
            return {"operation": op, "aoi_id": aoi_id, "utm_epsg": utm_epsg, "rows": [feats[0]["properties"]], "geojson": {"type": "FeatureCollection", "features": feats}, "saved_layer_id": saved_id}

    # 2. Shortest Path & Service Area Network Routing on OSM Roads
    if op in ("shortest_path", "service_area"):
        G = _build_road_graph(aoi_id, utm_epsg)
        nodes = list(G.nodes)

        def _nearest_node(lon: float, lat: float) -> tuple[float, float]:
            ux, uy = tf_to_utm.transform(lon, lat)
            return min(nodes, key=lambda n: (n[0] - ux) ** 2 + (n[1] - uy) ** 2)

        bbox_pts = json.loads(aoi_row.bbox_gj)["coordinates"][0]
        c_lon = sum(pt[0] for pt in bbox_pts) / len(bbox_pts)
        c_lat = sum(pt[1] for pt in bbox_pts) / len(bbox_pts)
        s_node = _nearest_node(float(p.get("start_lon", bbox_pts[0][0])), float(p.get("start_lat", bbox_pts[0][1])))

        if op == "shortest_path":
            t_node = _nearest_node(float(p.get("end_lon", c_lon)), float(p.get("end_lat", c_lat)))
            try:
                path_nodes = nx.shortest_path(G, source=s_node, target=t_node, weight="weight")
                total_len_m = nx.shortest_path_length(G, source=s_node, target=t_node, weight="weight")
            except nx.NetworkXNoPath as exc:
                raise SpatialAnalysisValidationError("No connected road path exists between the selected start and end nodes.") from exc

            line_utm = LineString(path_nodes)
            line_4326 = shp_transform(tf_to_4326.transform, line_utm)
            feats = [{"type": "Feature", "geometry": mapping(line_4326), "properties": {"length_meters": round(float(total_len_m), 2), "segments": len(path_nodes) - 1}}]
            saved_id = save_analysis_layer(aoi_id, save_as_layer, op, utm_epsg, feats, "#0ea5e9", project_id, user_id) if save_as_layer else None
            return {"operation": op, "aoi_id": aoi_id, "utm_epsg": utm_epsg, "rows": [feats[0]["properties"]], "geojson": {"type": "FeatureCollection", "features": feats}, "saved_layer_id": saved_id}

        # Service Area Isochrone polygon around s_node up to max_distance_meters
        max_d = max(50.0, min(float(p.get("max_distance_meters", 400.0)), 5000.0))
        reachable = nx.single_source_dijkstra_path_length(G, s_node, cutoff=max_d, weight="weight")
        reach_pts = [Point(n[0], n[1]) for n in reachable.keys()]
        if len(reach_pts) < 3:
            raise SpatialAnalysisValidationError("Service area distance reached fewer than 3 network vertices.")
        hull_utm = LineString([p_pt.coords[0] for p_pt in reach_pts]).convex_hull
        if hull_utm.area <= 0.0:
            hull_utm = hull_utm.buffer(15.0)
        hull_4326 = shp_transform(tf_to_4326.transform, hull_utm)
        feats = [{"type": "Feature", "geometry": mapping(hull_4326), "properties": {"cutoff_meters": max_d, "reachable_nodes": len(reach_pts), "area_sqm": round(float(hull_utm.area), 2)}}]
        saved_id = save_analysis_layer(aoi_id, save_as_layer, op, utm_epsg, feats, "#10b981", project_id, user_id) if save_as_layer else None
        return {"operation": op, "aoi_id": aoi_id, "utm_epsg": utm_epsg, "rows": [feats[0]["properties"]], "geojson": {"type": "FeatureCollection", "features": feats}, "saved_layer_id": saved_id}

    # 3. Zonal Statistics over AOI GeoTIFF
    if op == "zonal_statistics":
        if not aoi_row.raster_path or not Path(aoi_row.raster_path).exists():
            raise SpatialAnalysisValidationError(f"Zonal statistics requires an ingested raster for AOI '{aoi_id}'.")
        zone_table = "vlm_extracted_features" if p.get("zone_layer", "vlm_extracted_features") == "vlm_extracted_features" else "osm_buildings"
        band_idx = max(1, int(p.get("band_index", 1)))
        with eng.connect() as conn:
            zones = conn.execute(
                text(f"SELECT id, ST_AsGeoJSON(geom_utm) AS g FROM {zone_table} WHERE aoi_id = :aoi LIMIT 50;"),
                {"aoi": aoi_id},
            ).fetchall()
        if not zones:
            raise SpatialAnalysisValidationError(f"No polygons found in '{zone_table}' for AOI '{aoi_id}'.")

        rows_stats: List[Dict[str, Any]] = []
        feats: List[Dict[str, Any]] = []
        with rasterio.open(aoi_row.raster_path) as src:
            if band_idx > src.count:
                raise SpatialAnalysisValidationError(f"Band {band_idx} exceeds raster band count ({src.count}).")
            tf_zone_to_src = (
                Transformer.from_crs(f"EPSG:{utm_epsg}", src.crs, always_xy=True)
                if src.crs and src.crs.to_epsg() != utm_epsg
                else None
            )
            for z in zones:
                geom_utm = shape(json.loads(z.g))
                geom_mask = shp_transform(tf_zone_to_src.transform, geom_utm) if tf_zone_to_src is not None else geom_utm
                try:
                    out_arr, _ = rio_mask(src, [mapping(geom_mask)], crop=True, indexes=band_idx)
                    vals = out_arr[out_arr != (src.nodata if src.nodata is not None else -9999)]
                    if vals.size == 0:
                        continue
                    props = {
                        "zone_id": z.id,
                        "band_index": band_idx,
                        "pixel_count": int(vals.size),
                        "min_val": round(float(np.min(vals)), 3),
                        "mean_val": round(float(np.mean(vals)), 3),
                        "max_val": round(float(np.max(vals)), 3),
                        "std_val": round(float(np.std(vals)), 3),
                    }
                    rows_stats.append(props)
                    g4326 = shp_transform(tf_to_4326.transform, geom_utm)
                    feats.append({"type": "Feature", "id": z.id, "geometry": mapping(g4326), "properties": props})
                except ValueError:
                    continue
        return {"operation": op, "aoi_id": aoi_id, "utm_epsg": utm_epsg, "row_count": len(rows_stats), "rows": rows_stats, "geojson": {"type": "FeatureCollection", "features": feats}}

    # 4. Multi-Criteria Suitability Analysis on PostGIS UTM Grid
    if op == "multi_criteria_suitability":
        w_water = float(p.get("weight_water_proximity", 0.5))
        w_road = float(p.get("weight_road_proximity", 0.5))
        total_w = max(w_water + w_road, 1e-6)
        w_water /= total_w
        w_road /= total_w
        cell_size = max(50.0, min(float(p.get("grid_cell_meters", 150.0)), 1000.0))

        with eng.connect() as conn:
            grid_rows = conn.execute(
                text(
                    """
                    WITH env AS (
                        SELECT bbox_utm AS b FROM aois WHERE aoi_id = :aoi
                    ),
                    cells AS (
                        SELECT (ST_SquareGrid(:cell, env.b)).geom AS geom
                        FROM env
                    ),
                    scored AS (
                        SELECT row_number() OVER () AS cid,
                               c.geom,
                               COALESCE((SELECT MIN(ST_Distance(c.geom, w.geom_utm)) FROM osm_waterways w WHERE w.aoi_id = :aoi), 2000.0) AS d_water,
                               COALESCE((SELECT MIN(ST_Distance(c.geom, r.geom_utm)) FROM osm_roads r WHERE r.aoi_id = :aoi), 2000.0) AS d_road
                        FROM cells c, env
                        WHERE ST_Intersects(c.geom, env.b)
                    )
                    SELECT cid,
                           ROUND(d_water::numeric, 1) AS dist_water_m,
                           ROUND(d_road::numeric, 1) AS dist_road_m,
                           ROUND((:ww * GREATEST(0, 1 - d_water / 1500.0) + :wr * GREATEST(0, 1 - d_road / 1500.0))::numeric, 3) AS suitability_score,
                           ROUND(ST_Area(geom)::numeric, 2) AS area_sqm,
                           ST_AsGeoJSON(ST_Transform(ST_SetSRID(geom, :epsg), 4326)) AS geojson
                    FROM scored
                    ORDER BY suitability_score DESC
                    LIMIT 250;
                    """
                ),
                {"aoi": aoi_id, "cell": cell_size, "ww": w_water, "wr": w_road, "epsg": utm_epsg},
            ).fetchall()

        feats = []
        rows_out = []
        for r in grid_rows:
            props = {
                "cell_id": r.cid,
                "dist_water_m": float(r.dist_water_m),
                "dist_road_m": float(r.dist_road_m),
                "suitability_score": float(r.suitability_score),
                "area_sqm": float(r.area_sqm),
            }
            rows_out.append(props)
            if r.geojson:
                feats.append({"type": "Feature", "id": r.cid, "geometry": json.loads(r.geojson), "properties": props})

        saved_id = save_analysis_layer(aoi_id, save_as_layer or f"Suitability Grid ({int(cell_size)}m)", op, utm_epsg, feats, "#10b981", project_id, user_id) if (save_as_layer and feats) else None
        return {"operation": op, "aoi_id": aoi_id, "utm_epsg": utm_epsg, "row_count": len(rows_out), "rows": rows_out, "geojson": {"type": "FeatureCollection", "features": feats}, "saved_layer_id": saved_id}

    raise SpatialAnalysisValidationError(f"Unsupported advanced operation '{operation}'.")
