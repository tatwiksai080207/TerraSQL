from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import shape
from sqlalchemy import text

from db.connection import get_admin_engine
from src.ingestion.validators import flatten_shapely_geometry


class SpatialAnalysisValidationError(ValueError):
    """Raised when spatial analysis inputs, CRS, or required data prerequisites fail validation."""


LAYER_TABLE_MAP: Dict[str, str] = {
    "aoi_boundary": "aois",
    "osm_waterways": "osm_waterways",
    "osm_roads": "osm_roads",
    "osm_buildings": "osm_buildings",
    "vlm_extracted_features": "vlm_extracted_features",
}


def _resolve_layer_sql(layer_id: str, alias: str = "t") -> Tuple[str, str, Dict[str, Any]]:
    """Map built-in layer names or custom gis_layers UUIDs safely into SQL expressions over geom_utm."""
    lid = (layer_id or "").strip()
    if lid in LAYER_TABLE_MAP:
        tbl = LAYER_TABLE_MAP[lid]
        geom_col = f"{alias}.bbox_utm" if tbl == "aois" else f"{alias}.geom_utm"
        if tbl == "vlm_extracted_features":
            props_expr = f"jsonb_build_object('id', {alias}.id, 'class_label', {alias}.class_label, 'confidence', {alias}.confidence, 'area_sqm', {alias}.area_sqm)"
        elif tbl == "osm_buildings":
            props_expr = f"jsonb_build_object('id', {alias}.id, 'name', {alias}.name, 'building_type', {alias}.building_type)"
        elif tbl == "osm_roads":
            props_expr = f"jsonb_build_object('id', {alias}.id, 'name', {alias}.name, 'highway_type', {alias}.highway_type)"
        elif tbl == "osm_waterways":
            props_expr = f"jsonb_build_object('id', {alias}.id, 'name', {alias}.name, 'waterway_type', {alias}.waterway_type)"
        else:
            props_expr = f"jsonb_build_object('aoi_id', {alias}.aoi_id, 'name', {alias}.name)"
        return (
            f"{tbl} {alias}",
            f"{props_expr} AS props",
            {"where": f"{alias}.aoi_id = :aoi", "params": {}},
        )

    # Otherwise verify custom layer exists in gis_layers
    eng = get_admin_engine()
    with eng.connect() as conn:
        found = conn.execute(text("SELECT id FROM gis_layers WHERE id = :lid;"), {"lid": lid}).scalar()
    if not found:
        raise SpatialAnalysisValidationError(f"Layer '{layer_id}' does not exist.")
    return (
        f"spatial_analysis_features {alias}",
        f"{alias}.properties_json AS props",
        {"where": f"{alias}.aoi_id = :aoi AND {alias}.layer_id = :custom_{alias}", "params": {f"custom_{alias}": lid}},
    )


def save_analysis_layer(
    aoi_id: str,
    layer_name: str,
    operation_type: str,
    utm_epsg: int,
    features: List[Dict[str, Any]],
    style_color: str = "#a855f7",
    project_id: Optional[str] = "proj_terrasql_demo",
    user_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Persist computed analytical GeoJSON features into gis_layers + spatial_analysis_features."""
    if not features:
        return None
    layer_id = f"lyr_{uuid.uuid4().hex[:10]}"
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO gis_layers (
                    id, project_id, aoi_id, name, layer_type, source_table,
                    style_json, z_index, visible, opacity, group_name, metadata_json, created_by
                )
                VALUES (
                    :id, :pid, :aoi, :name, :ltype, 'spatial_analysis_features',
                    CAST(:style AS jsonb), 35, TRUE, 0.85, 'Spatial Analysis', CAST(:meta AS jsonb), :uid
                );
                """
            ),
            {
                "id": layer_id,
                "pid": project_id or "proj_terrasql_demo",
                "aoi": aoi_id,
                "name": layer_name[:120],
                "ltype": f"analysis_{operation_type}",
                "style": json.dumps({"stroke": style_color, "fill": style_color, "fillOpacity": 0.35, "width": 2.0}),
                "meta": json.dumps({"operation": operation_type, **(metadata or {})}),
                "uid": user_id,
            },
        )
        ins = text(
            """
            INSERT INTO spatial_analysis_features (
                layer_id, aoi_id, operation_type, properties_json, area_sqm, perimeter_m,
                geom_utm, geom_4326
            )
            VALUES (
                :lid, :aoi, :op, CAST(:props AS jsonb),
                COALESCE(:area, 0.0), COALESCE(:perim, 0.0),
                ST_SetSRID(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg), 0),
                ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326)
            );
            """
        )
        for feat in features[:1000]:
            geom = flatten_shapely_geometry(shape(feat["geometry"]))
            if geom is None or geom.is_empty:
                continue
            props = feat.get("properties") or {}
            conn.execute(
                ins,
                {
                    "lid": layer_id,
                    "aoi": aoi_id,
                    "op": operation_type,
                    "props": json.dumps(props),
                    "area": props.get("area_sqm"),
                    "perim": props.get("perimeter_m"),
                    "wkt": geom.wkt,
                    "epsg": int(utm_epsg),
                },
            )
    return layer_id


def run_vector_spatial_operation(
    aoi_id: str,
    operation: str,
    source_layer: str,
    target_layer: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    save_as_layer: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute validated metric UTM PostGIS spatial analysis operations cleanly."""
    op = (operation or "").strip().lower()
    p = params or {}
    eng = get_admin_engine()

    with eng.connect() as conn:
        aoi_row = conn.execute(
            text("SELECT aoi_id, utm_epsg, project_id FROM aois WHERE aoi_id = :aoi;"),
            {"aoi": aoi_id},
        ).fetchone()
        if not aoi_row:
            raise SpatialAnalysisValidationError(f"AOI '{aoi_id}' not found.")
        utm_epsg = int(aoi_row.utm_epsg)
        project_id = aoi_row.project_id or "proj_terrasql_demo"

    from_a, cols_a, meta_a = _resolve_layer_sql(source_layer, alias="a")
    geom_a = "a.bbox_utm" if source_layer == "aoi_boundary" else "a.geom_utm"
    q_params: Dict[str, Any] = {"aoi": aoi_id, "epsg": utm_epsg, **meta_a["params"]}
    extra_filter_a = ""
    if source_layer == "vlm_extracted_features" and p.get("class_label"):
        extra_filter_a = " AND LOWER(a.class_label) = :src_cls"
        q_params["src_cls"] = str(p["class_label"]).strip().lower()

    where_a = f"{meta_a['where']}{extra_filter_a}"
    rows_out: List[Dict[str, Any]] = []
    features_out: List[Dict[str, Any]] = []
    executed_sql = ""

    def _run_geom_sql(sql_str: str) -> None:
        nonlocal executed_sql
        executed_sql = sql_str.strip()
        with eng.connect() as conn:
            res = conn.execute(text(sql_str), q_params).fetchall()
        for idx, r in enumerate(res):
            mapping_row = dict(r._mapping)
            gj = mapping_row.pop("geojson", None)
            props_raw = mapping_row.pop("props", {}) or {}
            clean_props: Dict[str, Any] = {**(props_raw if isinstance(props_raw, dict) else {})}
            for k, v in mapping_row.items():
                clean_props[k] = float(v) if hasattr(v, "quantize") else v
            rows_out.append(clean_props)
            if gj:
                features_out.append({
                    "type": "Feature",
                    "id": clean_props.get("id", idx + 1),
                    "geometry": json.loads(gj),
                    "properties": clean_props,
                })

    if op == "buffer":
        dist = max(1.0, min(float(p.get("distance_meters", 200.0)), 15000.0))
        q_params["dist"] = dist
        _run_geom_sql(
            f"""
            SELECT {cols_a},
                   ROUND(ST_Area(ST_Buffer({geom_a}, :dist))::numeric, 2) AS area_sqm,
                   ROUND(ST_Perimeter(ST_Buffer({geom_a}, :dist))::numeric, 2) AS perimeter_m,
                   ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_Buffer({geom_a}, :dist), :epsg), 4326)) AS geojson
            FROM {from_a}
            WHERE {where_a}
            LIMIT 500;
            """
        )

    elif op in ("intersection", "union", "difference", "clip", "spatial_join", "nearest_neighbor", "within", "contains", "overlaps", "touches", "distance"):
        if not target_layer:
            raise SpatialAnalysisValidationError(f"Operation '{op}' requires 'target_layer'.")
        from_b, _, meta_b = _resolve_layer_sql(target_layer, alias="b")
        geom_b = "b.bbox_utm" if target_layer == "aoi_boundary" else "b.geom_utm"
        q_params.update(meta_b["params"])
        where_b = meta_b["where"]

        if op == "intersection" or op == "clip":
            _run_geom_sql(
                f"""
                WITH b_union AS (
                    SELECT ST_Union({geom_b}) AS geom FROM {from_b} WHERE {where_b}
                ),
                ix AS (
                    SELECT {cols_a},
                           ST_Intersection({geom_a}, b_union.geom) AS inter_geom,
                           ST_Dimension({geom_a}) AS dim_a,
                           ST_Dimension(b_union.geom) AS dim_b
                    FROM {from_a}, b_union
                    WHERE {where_a}
                      AND b_union.geom IS NOT NULL
                      AND ST_Intersects({geom_a}, b_union.geom)
                )
                SELECT props,
                       ROUND(ST_Area(inter_geom)::numeric, 2) AS area_sqm,
                       ST_AsGeoJSON(ST_Transform(ST_SetSRID(inter_geom, :epsg), 4326)) AS geojson
                FROM ix
                WHERE NOT ST_IsEmpty(inter_geom)
                  AND (NOT (dim_a = 2 AND dim_b = 2) OR ST_Area(inter_geom) > 0.01)
                LIMIT 500;
                """
            )
        elif op == "difference":
            _run_geom_sql(
                f"""
                WITH b_union AS (
                    SELECT ST_Union({geom_b}) AS geom FROM {from_b} WHERE {where_b}
                )
                SELECT {cols_a},
                       ROUND(ST_Area(COALESCE(ST_Difference({geom_a}, b_union.geom), {geom_a}))::numeric, 2) AS area_sqm,
                       ST_AsGeoJSON(ST_Transform(ST_SetSRID(COALESCE(ST_Difference({geom_a}, b_union.geom), {geom_a}), :epsg), 4326)) AS geojson
                FROM {from_a}, b_union
                WHERE {where_a}
                  AND NOT ST_IsEmpty(COALESCE(ST_Difference({geom_a}, b_union.geom), {geom_a}))
                LIMIT 500;
                """
            )
        elif op == "union":
            _run_geom_sql(
                f"""
                WITH combined AS (
                    SELECT {geom_a} AS g FROM {from_a} WHERE {where_a}
                    UNION ALL
                    SELECT {geom_b} AS g FROM {from_b} WHERE {where_b}
                )
                SELECT 'union' AS layer_op,
                       ROUND(ST_Area(ST_Union(g))::numeric, 2) AS area_sqm,
                       ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_Union(g), :epsg), 4326)) AS geojson
                FROM combined
                HAVING ST_Union(g) IS NOT NULL;
                """
            )
        elif op in ("within", "contains", "overlaps", "touches"):
            pred_fn = {"within": "ST_Within", "contains": "ST_Contains", "overlaps": "ST_Overlaps", "touches": "ST_Touches"}[op]
            _run_geom_sql(
                f"""
                SELECT {cols_a},
                       ROUND(ST_Area({geom_a})::numeric, 2) AS area_sqm,
                       ST_AsGeoJSON(ST_Transform(ST_SetSRID({geom_a}, :epsg), 4326)) AS geojson
                FROM {from_a}
                WHERE {where_a}
                  AND EXISTS (
                      SELECT 1 FROM {from_b} WHERE {where_b} AND {pred_fn}({geom_a}, {geom_b})
                  )
                LIMIT 500;
                """
            )
        elif op in ("spatial_join", "nearest_neighbor", "distance"):
            import math
            try:
                max_dist = float(p.get("distance_meters", 500.0))
            except (TypeError, ValueError) as exc:
                raise SpatialAnalysisValidationError("distance_meters must be a finite number.") from exc
            if not math.isfinite(max_dist) or max_dist <= 0:
                raise SpatialAnalysisValidationError("distance_meters must be > 0 and finite.")
            q_params["max_dist"] = max_dist
            join_cond = f"ST_DWithin({geom_a}, {geom_b}, :max_dist)" if op == "spatial_join" else "TRUE"
            _run_geom_sql(
                f"""
                SELECT {cols_a},
                       nn.nearest_distance_m,
                       ROUND(ST_Area({geom_a})::numeric, 2) AS area_sqm,
                       ST_AsGeoJSON(ST_Transform(ST_SetSRID({geom_a}, :epsg), 4326)) AS geojson
                FROM {from_a}
                CROSS JOIN LATERAL (
                    SELECT ROUND(ST_Distance({geom_a}, {geom_b})::numeric, 2) AS nearest_distance_m
                    FROM {from_b}
                    WHERE {where_b} AND {join_cond}
                    ORDER BY {geom_a} <-> {geom_b}
                    LIMIT 1
                ) nn
                WHERE {where_a}
                ORDER BY nn.nearest_distance_m ASC
                LIMIT 500;
                """
            )

    elif op == "dissolve":
        _run_geom_sql(
            f"""
            SELECT COUNT(*) AS merged_count,
                   ROUND(ST_Area(ST_Union({geom_a}))::numeric, 2) AS area_sqm,
                   ROUND(ST_Perimeter(ST_Union({geom_a}))::numeric, 2) AS perimeter_m,
                   ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_Union({geom_a}), :epsg), 4326)) AS geojson
            FROM {from_a}
            WHERE {where_a}
            HAVING ST_Union({geom_a}) IS NOT NULL;
            """
        )

    elif op in ("area", "perimeter", "centroid", "bbox", "filter"):
        geom_out_expr = (
            f"ST_Centroid({geom_a})"
            if op == "centroid"
            else f"ST_Envelope({geom_a})"
            if op == "bbox"
            else geom_a
        )
        min_area = float(p.get("min_area_sqm", 0.0))
        q_params["min_area"] = min_area
        _run_geom_sql(
            f"""
            SELECT {cols_a},
                   ROUND(ST_Area({geom_a})::numeric, 2) AS area_sqm,
                   ROUND(ST_Perimeter({geom_a})::numeric, 2) AS perimeter_m,
                   ST_AsGeoJSON(ST_Transform(ST_SetSRID({geom_out_expr}, :epsg), 4326)) AS geojson
            FROM {from_a}
            WHERE {where_a} AND ST_Area({geom_a}) >= :min_area
            ORDER BY ST_Area({geom_a}) DESC
            LIMIT 500;
            """
        )

    elif op == "clustering":
        eps_m = max(5.0, min(float(p.get("eps_meters", 75.0)), 5000.0))
        min_pts = max(2, min(int(p.get("min_points", 3)), 50))
        q_params.update({"eps_m": eps_m, "min_pts": min_pts})
        _run_geom_sql(
            f"""
            WITH clustered AS (
                SELECT {geom_a} AS g,
                       ST_ClusterDBSCAN(ST_Centroid({geom_a}), eps := :eps_m, minpoints := :min_pts) OVER () AS cluster_id
                FROM {from_a}
                WHERE {where_a}
            )
            SELECT cluster_id,
                   COUNT(*) AS feature_count,
                   ROUND(ST_Area(ST_ConvexHull(ST_Collect(g)))::numeric, 2) AS area_sqm,
                   ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_ConvexHull(ST_Collect(g)), :epsg), 4326)) AS geojson
            FROM clustered
            WHERE cluster_id IS NOT NULL
            GROUP BY cluster_id
            ORDER BY feature_count DESC;
            """
        )

    elif op in ("density", "heatmap"):
        cell_m = max(25.0, min(float(p.get("grid_cell_meters", p.get("eps_meters", 150.0))), 2500.0))
        q_params["cell_m"] = cell_m
        _run_geom_sql(
            f"""
            WITH env AS (
                SELECT bbox_utm AS b FROM aois WHERE aoi_id = :aoi
            ),
            grid AS (
                SELECT row_number() OVER () AS cell_id, (ST_SquareGrid(:cell_m, env.b)).geom AS geom
                FROM env
            )
            SELECT grid.cell_id,
                   COUNT(*) AS feature_count,
                   ROUND((COUNT(*) / GREATEST(ST_Area(grid.geom) / 1000000.0, 1e-6))::numeric, 2) AS density_per_sqkm,
                   ROUND(ST_Area(grid.geom)::numeric, 2) AS area_sqm,
                   ST_AsGeoJSON(ST_Transform(ST_SetSRID(grid.geom, :epsg), 4326)) AS geojson
            FROM grid
            JOIN {from_a}
              ON {where_a} AND ST_Intersects(grid.geom, ST_Centroid({geom_a}))
            GROUP BY grid.cell_id, grid.geom
            ORDER BY feature_count DESC
            LIMIT 400;
            """
        )

    else:
        raise SpatialAnalysisValidationError(f"Unsupported vector spatial operation '{operation}'.")

    saved_layer_id = None
    if save_as_layer and features_out:
        saved_layer_id = save_analysis_layer(
            aoi_id=aoi_id,
            layer_name=save_as_layer,
            operation_type=op,
            utm_epsg=utm_epsg,
            features=features_out,
            project_id=project_id,
            user_id=user_id,
            metadata={"source_layer": source_layer, "target_layer": target_layer, "params": p},
        )

    return {
        "operation": op,
        "aoi_id": aoi_id,
        "utm_epsg": utm_epsg,
        "row_count": len(rows_out),
        "rows": rows_out,
        "geojson": {"type": "FeatureCollection", "features": features_out},
        "sql": executed_sql,
        "saved_layer_id": saved_layer_id,
    }
