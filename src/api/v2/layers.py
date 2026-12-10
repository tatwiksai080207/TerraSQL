from __future__ import annotations

import json
import math
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine, get_readonly_engine
from src.api.deps import record_audit_log
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_current_user, get_optional_user

router = APIRouter(prefix="/api/v2/layers", tags=["Map Layers & Vector Serving"])


class LayerUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    visible: Optional[bool] = None
    opacity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    z_index: Optional[int] = None
    group_name: Optional[str] = Field(default=None, max_length=64)
    style_json: Optional[Dict[str, Any]] = None


def _parse_bbox_param(bbox: Optional[str]) -> Optional[tuple[float, float, float, float]]:
    if not bbox:
        return None
    try:
        parts = [float(p.strip()) for p in bbox.split(",")]
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="bbox query parameter must contain four finite numbers: 'min_lon,min_lat,max_lon,max_lat'.",
        ) from exc
    if len(parts) != 4 or any(not math.isfinite(p) for p in parts):
        raise HTTPException(status_code=422, detail="bbox query parameter must be 'min_lon,min_lat,max_lon,max_lat'.")
    return parts[0], parts[1], parts[2], parts[3]


@router.get("/{aoi_id}")
def list_aoi_layers(
    aoi_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """List built in geospatial layers and persisted analytical/custom GIS layers for an AOI."""
    check_aoi_access(aoi_id, user, require_write=False)
    ro = get_readonly_engine()
    with ro.connect() as conn:
        counts = conn.execute(
            text(
                """
                SELECT
                    (SELECT count(*) FROM aois WHERE aoi_id = :aoi) AS boundary_cnt,
                    (SELECT count(*) FROM osm_waterways WHERE aoi_id = :aoi) AS water_cnt,
                    (SELECT count(*) FROM osm_roads WHERE aoi_id = :aoi) AS roads_cnt,
                    (SELECT count(*) FROM osm_buildings WHERE aoi_id = :aoi) AS bldg_cnt,
                    (SELECT count(*) FROM vlm_extracted_features WHERE aoi_id = :aoi) AS vlm_cnt;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()

        vlm_classes = conn.execute(
            text(
                """
                SELECT class_label, cleaning_mode, count(*) AS cnt
                FROM vlm_extracted_features
                WHERE aoi_id = :aoi
                GROUP BY class_label, cleaning_mode
                ORDER BY cnt DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

        custom_rows = conn.execute(
            text(
                """
                SELECT g.id, g.name, g.layer_type, g.source_table, g.style_json, g.z_index,
                       g.visible, g.opacity, g.group_name, g.metadata_json, g.created_at,
                       (SELECT count(*) FROM spatial_analysis_features s WHERE s.layer_id = g.id) AS feat_count
                FROM gis_layers g
                WHERE g.aoi_id = :aoi
                ORDER BY g.z_index DESC, g.created_at DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

    builtin_layers: List[Dict[str, Any]] = [
        {
            "id": "aoi_boundary",
            "name": "AOI Study Boundary",
            "layer_type": "boundary",
            "group_name": "Reference",
            "feature_count": int(counts.boundary_cnt or 0),
            "visible": True,
            "opacity": 0.9,
            "z_index": 5,
            "style_json": {"stroke": "#f59e0b", "fill": "#f59e0b", "fillOpacity": 0.08, "width": 2.5},
            "attribution": "TerraSQL AOI Registry",
            "editable": False,
        },
        {
            "id": "osm_waterways",
            "name": "OSM Waterways",
            "layer_type": "vector_line",
            "group_name": "OpenStreetMap",
            "feature_count": int(counts.water_cnt or 0),
            "visible": True,
            "opacity": 0.85,
            "z_index": 15,
            "style_json": {"stroke": "#0ea5e9", "fill": "#0ea5e9", "fillOpacity": 0.25, "width": 2.0},
            "attribution": "OpenStreetMap Contributors (ODbL)",
            "editable": False,
        },
        {
            "id": "osm_roads",
            "name": "OSM Road Network",
            "layer_type": "vector_line",
            "group_name": "OpenStreetMap",
            "feature_count": int(counts.roads_cnt or 0),
            "visible": False,
            "opacity": 0.8,
            "z_index": 12,
            "style_json": {"stroke": "#94a3b8", "fill": "#94a3b8", "fillOpacity": 0.2, "width": 1.6},
            "attribution": "OpenStreetMap Contributors (ODbL)",
            "editable": False,
        },
        {
            "id": "osm_buildings",
            "name": "OSM Building Footprints",
            "layer_type": "vector_polygon_3d",
            "group_name": "OpenStreetMap",
            "feature_count": int(counts.bldg_cnt or 0),
            "visible": False,
            "opacity": 0.75,
            "z_index": 10,
            "style_json": {"stroke": "#818cf8", "fill": "#6366f1", "fillOpacity": 0.35, "width": 1.2},
            "attribution": "OpenStreetMap Contributors (ODbL) · Estimated 3D Extrusion",
            "editable": False,
        },
        {
            "id": "vlm_extracted_features",
            "name": "AI Extracted Features",
            "layer_type": "vlm_polygon",
            "group_name": "Vision AI",
            "feature_count": int(counts.vlm_cnt or 0),
            "classes": [
                {"class_label": r.class_label, "cleaning_mode": r.cleaning_mode, "count": int(r.cnt)}
                for r in vlm_classes
            ],
            "visible": True,
            "opacity": 0.85,
            "z_index": 25,
            "style_json": {"stroke": "#34d399", "fill": "#10b981", "fillOpacity": 0.4, "width": 2.0},
            "attribution": "TerraSQL Sequential FP16 Vision Engine",
            "editable": True,
        },
    ]

    custom_layers = [
        {
            "id": r.id,
            "name": r.name,
            "layer_type": r.layer_type,
            "group_name": r.group_name,
            "feature_count": int(r.feat_count or 0),
            "visible": bool(r.visible),
            "opacity": float(r.opacity),
            "z_index": int(r.z_index),
            "style_json": r.style_json or {},
            "metadata_json": r.metadata_json or {},
            "attribution": "TerraSQL Spatial Analysis",
            "editable": False,
            "is_custom": True,
        }
        for r in custom_rows
    ]

    return {
        "aoi_id": aoi_id,
        "builtin_layers": builtin_layers,
        "custom_layers": custom_layers,
    }


@router.get("/{aoi_id}/features")
def get_layer_features_geojson(
    aoi_id: str,
    layer: str = Query(..., description="Layer key or custom gis_layers.id"),
    bbox: Optional[str] = Query(default=None, description="Optional WGS84 viewport bbox filter: minLon,minLat,maxLon,maxLat"),
    class_label: Optional[str] = Query(default=None),
    cleaning_mode: Optional[str] = Query(default=None),
    simplify_deg: float = Query(default=0.0, ge=0.0, le=0.01),
    limit: int = Query(default=500, ge=1, le=2500),
    offset: int = Query(default=0, ge=0),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Stream viewport filtered and paginated GeoJSON FeatureCollection for CesiumJS rendering."""
    check_aoi_access(aoi_id, user, require_write=False)
    parsed_bbox = _parse_bbox_param(bbox)
    ro = get_readonly_engine()

    geom_expr = (
        "ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom_4326, :simp))"
        if simplify_deg > 0
        else "ST_AsGeoJSON(geom_4326)"
    )
    bbox_clause = (
        " AND ST_Intersects(geom_4326, ST_MakeEnvelope(:min_x, :min_y, :max_x, :max_y, 4326))"
        if parsed_bbox
        else ""
    )
    params: Dict[str, Any] = {"aoi": aoi_id, "lim": limit, "off": offset, "simp": simplify_deg}
    if parsed_bbox:
        params.update({
            "min_x": parsed_bbox[0],
            "min_y": parsed_bbox[1],
            "max_x": parsed_bbox[2],
            "max_y": parsed_bbox[3],
        })

    features: List[Dict[str, Any]] = []
    with ro.connect() as conn:
        if layer == "aoi_boundary":
            b_expr = "ST_AsGeoJSON(bbox_4326) AS geojson"
            rows = conn.execute(
                text(f"SELECT aoi_id, name, source_type, gsd_meters, utm_epsg, status, {b_expr} FROM aois WHERE aoi_id = :aoi"),
                params,
            ).fetchall()
            for r in rows:
                if r.geojson:
                    features.append({
                        "type": "Feature",
                        "id": f"aoi:{r.aoi_id}",
                        "geometry": json.loads(r.geojson),
                        "properties": {
                            "layer": "aoi_boundary",
                            "aoi_id": r.aoi_id,
                            "name": r.name,
                            "utm_epsg": r.utm_epsg,
                            "gsd_meters": r.gsd_meters,
                        },
                    })

        elif layer == "osm_waterways":
            rows = conn.execute(
                text(
                    f"""
                    SELECT id, osm_id, name, waterway_type, {geom_expr} AS geojson
                    FROM osm_waterways
                    WHERE aoi_id = :aoi {bbox_clause}
                    ORDER BY id LIMIT :lim OFFSET :off;
                    """
                ),
                params,
            ).fetchall()
            for r in rows:
                if r.geojson:
                    features.append({
                        "type": "Feature",
                        "id": f"water:{r.id}",
                        "geometry": json.loads(r.geojson),
                        "properties": {
                            "layer": "osm_waterways",
                            "id": r.id,
                            "osm_id": r.osm_id,
                            "name": r.name,
                            "waterway_type": r.waterway_type,
                        },
                    })

        elif layer == "osm_roads":
            rows = conn.execute(
                text(
                    f"""
                    SELECT id, osm_id, name, highway_type, {geom_expr} AS geojson
                    FROM osm_roads
                    WHERE aoi_id = :aoi {bbox_clause}
                    ORDER BY id LIMIT :lim OFFSET :off;
                    """
                ),
                params,
            ).fetchall()
            for r in rows:
                if r.geojson:
                    features.append({
                        "type": "Feature",
                        "id": f"road:{r.id}",
                        "geometry": json.loads(r.geojson),
                        "properties": {
                            "layer": "osm_roads",
                            "id": r.id,
                            "osm_id": r.osm_id,
                            "name": r.name,
                            "highway_type": r.highway_type,
                        },
                    })

        elif layer == "osm_buildings":
            rows = conn.execute(
                text(
                    f"""
                    SELECT id, osm_id, name, building_type, area_sqm, {geom_expr} AS geojson
                    FROM osm_buildings
                    WHERE aoi_id = :aoi {bbox_clause}
                    ORDER BY id LIMIT :lim OFFSET :off;
                    """
                ),
                params,
            ).fetchall()
            for r in rows:
                if r.geojson:
                    area = float(r.area_sqm or 80.0)
                    est_height = round(max(4.0, min(28.0, math.sqrt(max(area, 1.0)) * 0.35)), 1)
                    features.append({
                        "type": "Feature",
                        "id": f"bldg:{r.id}",
                        "geometry": json.loads(r.geojson),
                        "properties": {
                            "layer": "osm_buildings",
                            "id": r.id,
                            "osm_id": r.osm_id,
                            "name": r.name,
                            "building_type": r.building_type,
                            "area_sqm": area,
                            "estimated_height_m": est_height,
                            "is_height_measured": False,
                            "height_source": "Estimated from footprint area (not LiDAR measured)",
                        },
                    })

        elif layer == "vlm_extracted_features":
            extra = ""
            if class_label:
                extra += " AND LOWER(class_label) = :cls"
                params["cls"] = class_label.strip().lower()
            if cleaning_mode:
                extra += " AND cleaning_mode = :cm"
                params["cm"] = cleaning_mode.strip()

            rows = conn.execute(
                text(
                    f"""
                    SELECT id, class_label, extraction_mode, cleaning_mode, confidence,
                           remoteclip_prob, gdino_score, sam_iou, bbox_xyxy, crop_path,
                           review_status, area_sqm, vertex_count, imagery_id, job_id,
                           {geom_expr} AS geojson
                    FROM vlm_extracted_features
                    WHERE aoi_id = :aoi {extra} {bbox_clause}
                    ORDER BY id LIMIT :lim OFFSET :off;
                    """
                ),
                params,
            ).fetchall()
            for r in rows:
                if r.geojson:
                    features.append({
                        "type": "Feature",
                        "id": f"vlm:{r.id}",
                        "geometry": json.loads(r.geojson),
                        "properties": {
                            "layer": "vlm_extracted_features",
                            "id": r.id,
                            "class_label": r.class_label,
                            "extraction_mode": r.extraction_mode,
                            "cleaning_mode": r.cleaning_mode,
                            "confidence": r.confidence,
                            "remoteclip_prob": r.remoteclip_prob,
                            "gdino_score": r.gdino_score,
                            "sam_iou": r.sam_iou,
                            "bbox_xyxy": r.bbox_xyxy,
                            "crop_path": r.crop_path,
                            "review_status": r.review_status,
                            "area_sqm": r.area_sqm,
                            "vertex_count": r.vertex_count,
                            "imagery_id": r.imagery_id,
                            "job_id": r.job_id,
                        },
                    })
        else:
            params["lid"] = layer
            rows = conn.execute(
                text(
                    f"""
                    SELECT id, operation_type, properties_json, area_sqm, perimeter_m,
                           {geom_expr} AS geojson
                    FROM spatial_analysis_features
                    WHERE aoi_id = :aoi AND layer_id = :lid {bbox_clause}
                    ORDER BY id LIMIT :lim OFFSET :off;
                    """
                ),
                params,
            ).fetchall()
            for r in rows:
                if r.geojson:
                    features.append({
                        "type": "Feature",
                        "id": f"{layer}:{r.id}",
                        "geometry": json.loads(r.geojson),
                        "properties": {
                            **(r.properties_json or {}),
                            "layer": layer,
                            "id": r.id,
                            "operation_type": r.operation_type,
                            "area_sqm": r.area_sqm,
                            "perimeter_m": r.perimeter_m,
                        },
                    })

    return {
        "type": "FeatureCollection",
        "layer": layer,
        "aoi_id": aoi_id,
        "count": len(features),
        "limit": limit,
        "offset": offset,
        "features": features,
    }


@router.patch("/{layer_id}")
def update_custom_layer(
    layer_id: str,
    payload: LayerUpdateRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Update visibility, styling, name, or stacking z_index for a custom GIS layer."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        existing = conn.execute(
            text("SELECT id, aoi_id FROM gis_layers WHERE id = :lid;"),
            {"lid": layer_id},
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail=f"Custom layer '{layer_id}' not found.")
        check_aoi_access(existing.aoi_id, user, require_write=True)

        if payload.name is not None:
            conn.execute(text("UPDATE gis_layers SET name = :n, updated_at = NOW() WHERE id = :lid;"), {"n": payload.name.strip(), "lid": layer_id})
        if payload.visible is not None:
            conn.execute(text("UPDATE gis_layers SET visible = :v, updated_at = NOW() WHERE id = :lid;"), {"v": payload.visible, "lid": layer_id})
        if payload.opacity is not None:
            conn.execute(text("UPDATE gis_layers SET opacity = :o, updated_at = NOW() WHERE id = :lid;"), {"o": payload.opacity, "lid": layer_id})
        if payload.z_index is not None:
            conn.execute(text("UPDATE gis_layers SET z_index = :z, updated_at = NOW() WHERE id = :lid;"), {"z": payload.z_index, "lid": layer_id})
        if payload.group_name is not None:
            conn.execute(text("UPDATE gis_layers SET group_name = :g, updated_at = NOW() WHERE id = :lid;"), {"g": payload.group_name, "lid": layer_id})
        if payload.style_json is not None:
            conn.execute(text("UPDATE gis_layers SET style_json = CAST(:s AS jsonb), updated_at = NOW() WHERE id = :lid;"), {"s": json.dumps(payload.style_json), "lid": layer_id})

    record_audit_log(action="layer.update", user_id=user.id, aoi_id=existing.aoi_id, detail=layer_id, request=request)
    return {"status": "updated", "layer_id": layer_id}


@router.post("/{layer_id}/duplicate")
def duplicate_custom_layer(
    layer_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Duplicate a custom GIS layer along with its spatial features."""
    eng = get_admin_engine()
    new_id = f"lyr_{uuid.uuid4().hex[:10]}"
    with eng.begin() as conn:
        src = conn.execute(
            text(
                "SELECT project_id, aoi_id, name, layer_type, source_table, filter_json, style_json, z_index, visible, opacity, group_name, metadata_json "
                "FROM gis_layers WHERE id = :lid;"
            ),
            {"lid": layer_id},
        ).fetchone()
        if not src:
            raise HTTPException(status_code=404, detail=f"Custom layer '{layer_id}' not found.")
        check_aoi_access(src.aoi_id, user, require_write=True)

        conn.execute(
            text(
                """
                INSERT INTO gis_layers (id, project_id, aoi_id, name, layer_type, source_table, filter_json,
                                        style_json, z_index, visible, opacity, group_name, metadata_json, created_by)
                VALUES (:nid, :pid, :aoi, :name, :ltype, :stbl, CAST(:fj AS jsonb),
                        CAST(:sj AS jsonb), :z, :vis, :op, :grp, CAST(:mj AS jsonb), :uid);
                """
            ),
            {
                "nid": new_id,
                "pid": src.project_id,
                "aoi": src.aoi_id,
                "name": f"{src.name} (Copy)",
                "ltype": src.layer_type,
                "stbl": src.source_table,
                "fj": json.dumps(src.filter_json or {}),
                "sj": json.dumps(src.style_json or {}),
                "z": int(src.z_index) + 1,
                "vis": src.visible,
                "op": src.opacity,
                "grp": src.group_name,
                "mj": json.dumps(src.metadata_json or {}),
                "uid": user.id,
            },
        )
        conn.execute(
            text(
                """
                INSERT INTO spatial_analysis_features (layer_id, aoi_id, operation_type, properties_json, area_sqm, perimeter_m, geom_utm, geom_4326)
                SELECT :nid, aoi_id, operation_type, properties_json, area_sqm, perimeter_m, geom_utm, geom_4326
                FROM spatial_analysis_features
                WHERE layer_id = :old_id;
                """
            ),
            {"nid": new_id, "old_id": layer_id},
        )
    record_audit_log(action="layer.duplicate", user_id=user.id, aoi_id=src.aoi_id, detail=f"{layer_id} -> {new_id}", request=request)
    return {"status": "duplicated", "new_layer_id": new_id}


@router.delete("/{layer_id}")
def delete_custom_layer(
    layer_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    """Delete a custom GIS layer and its analytical features."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        existing = conn.execute(text("SELECT aoi_id FROM gis_layers WHERE id = :lid;"), {"lid": layer_id}).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail=f"Custom layer '{layer_id}' not found.")
        check_aoi_access(existing.aoi_id, user, require_write=True)
        conn.execute(text("DELETE FROM gis_layers WHERE id = :lid;"), {"lid": layer_id})
    record_audit_log(action="layer.delete", user_id=user.id, aoi_id=existing.aoi_id, detail=layer_id, request=request)
    return {"status": "deleted", "layer_id": layer_id}
