from __future__ import annotations

import json
import uuid
from typing import Any, Callable, Dict, List, Optional, Set

from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine, get_readonly_engine
from src.agent.orchestrator import GeoAgentOrchestrator
from src.auth.dependencies import AuthenticatedUser, can_write_aoi, check_aoi_access, get_accessible_aoi_ids, require_project_access
from src.ingestion.aoi_service import create_aoi_record_pending, run_aoi_ingestion_job
from src.ingestion.geocoder import geocode_query
from src.vision.detection_service import run_detection_job
from src.workers.celery_app import dispatch_background_job


class ToolExecutionResult(BaseModel):
    tool_name: str
    status: str = "ok"  # ok | confirmation_required | error
    factual_basis: str = "postgis_computed"
    summary: str
    data: Dict[str, Any] = Field(default_factory=dict)
    geojson: Optional[Dict[str, Any]] = None
    sql: Optional[str] = None
    map_action: Optional[Dict[str, Any]] = None
    warnings: List[str] = Field(default_factory=list)


COSTLY_OR_MUTATING_TOOLS: Set[str] = {"detect_objects", "create_aoi"}


def _safe_layer_table(layer_name: str) -> str:
    allowed = {
        "osm_waterways": "osm_waterways",
        "waterways": "osm_waterways",
        "osm_roads": "osm_roads",
        "roads": "osm_roads",
        "osm_buildings": "osm_buildings",
        "buildings": "osm_buildings",
        "vlm_extracted_features": "vlm_extracted_features",
        "vlm": "vlm_extracted_features",
    }
    key = (layer_name or "").strip().lower()
    if key not in allowed:
        raise ValueError(f"Unsupported spatial layer '{layer_name}'. Allowed: {sorted(set(allowed.values()))}")
    return allowed[key]


def tool_search_location(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    q = str(args.get("query") or "").strip()
    if not q:
        return ToolExecutionResult(tool_name="search_location", status="error", summary="Location query is required.")
    hits = geocode_query(q, limit=5)
    map_action = None
    if hits:
        map_action = {"type": "fly_to", "lon": hits[0]["lon"], "lat": hits[0]["lat"], "height": 5000}
    return ToolExecutionResult(
        tool_name="search_location",
        factual_basis="external_geocoder",
        summary=f"Found {len(hits)} location candidate(s) for '{q}'." if hits else f"No geocoding matches found for '{q}'.",
        data={"results": hits},
        map_action=map_action,
    )


def tool_create_aoi(
    args: Dict[str, Any],
    aoi_id: str,
    user: Optional[AuthenticatedUser],
    confirmed: bool = False,
) -> ToolExecutionResult:
    if not confirmed:
        return ToolExecutionResult(
            tool_name="create_aoi",
            status="confirmation_required",
            factual_basis="assistant_action_gate",
            summary=f"Creating a new AOI '{args.get('aoi_id') or args.get('name')}' will fetch OSM layers and satellite imagery. Confirm to proceed.",
            data={"pending_args": args},
        )
    new_id = str(args.get("aoi_id") or f"aoi_{uuid.uuid4().hex[:6]}").strip().lower().replace(" ", "_")
    name = str(args.get("name") or new_id)
    bbox = args.get("bbox")
    if not bbox or len(bbox) != 4:
        return ToolExecutionResult(tool_name="create_aoi", status="error", summary="create_aoi requires bbox [minLon, minLat, maxLon, maxLat].")
    project_id = str(args.get("project_id") or "proj_terrasql_demo")
    require_project_access(project_id, user, min_permission="editor")
    imagery_source = str(args.get("imagery_source") or "stac_auto")
    ingest_osm = bool(args.get("ingest_osm", True))
    reg = create_aoi_record_pending(
        aoi_id=new_id,
        name=name,
        bbox_4326=[float(x) for x in bbox],
        project_id=project_id,
        owner_id=user.id if user else None,
        source_type=imagery_source,
    )
    job = dispatch_background_job(
        job_type="aoi_ingestion",
        aoi_id=reg["aoi_id"],
        project_id=project_id,
        user_id=user.id if user else None,
        queue_name="cpu",
        params={**reg, "imagery_source": imagery_source, "ingest_osm": ingest_osm},
        celery_task_name="src.workers.tasks.run_aoi_ingestion_task",
        embedded_fn=lambda jid: run_aoi_ingestion_job(
            job_id=jid,
            aoi_id=reg["aoi_id"],
            bbox_4326=tuple(reg["bbox_4326"]),
            utm_epsg=int(reg["utm_epsg"]),
            imagery_source=imagery_source,
            ingest_osm=ingest_osm,
            project_id=project_id,
        ),
    )
    return ToolExecutionResult(
        tool_name="create_aoi",
        factual_basis="postgis_computed",
        summary=f"Dispatched async AOI ingestion job {job['id']} for '{new_id}' (EPSG:{reg['utm_epsg']}).",
        data={"aoi": reg, "job": job},
    )


def tool_list_layers(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    ro = get_readonly_engine()
    with ro.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT a.aoi_id, a.name, a.utm_epsg, a.gsd_meters,
                       (SELECT count(*) FROM osm_waterways w WHERE w.aoi_id = a.aoi_id) AS waterways,
                       (SELECT count(*) FROM osm_roads r WHERE r.aoi_id = a.aoi_id) AS roads,
                       (SELECT count(*) FROM osm_buildings b WHERE b.aoi_id = a.aoi_id) AS buildings,
                       (SELECT count(*) FROM vlm_extracted_features v WHERE v.aoi_id = a.aoi_id) AS vlm_features,
                       (SELECT count(*) FROM gis_layers g WHERE g.aoi_id = a.aoi_id) AS custom_layers
                FROM aois a WHERE a.aoi_id = :aoi;
                """
            ),
            {"aoi": target_aoi},
        ).fetchone()
    if not row:
        return ToolExecutionResult(tool_name="list_layers", status="error", summary=f"AOI '{target_aoi}' not found.")
    data = {
        "aoi_id": row.aoi_id,
        "name": row.name,
        "utm_epsg": row.utm_epsg,
        "gsd_meters": row.gsd_meters,
        "counts": {
            "osm_waterways": int(row.waterways),
            "osm_roads": int(row.roads),
            "osm_buildings": int(row.buildings),
            "vlm_extracted_features": int(row.vlm_features),
            "custom_layers": int(row.custom_layers),
        },
    }
    return ToolExecutionResult(
        tool_name="list_layers",
        summary=f"AOI '{row.aoi_id}' (EPSG:{row.utm_epsg}) contains {row.vlm_features} AI features, {row.buildings} OSM buildings, {row.roads} roads, {row.waterways} waterways, and {row.custom_layers} analytical layers.",
        data=data,
    )


def tool_detect_objects(
    args: Dict[str, Any],
    aoi_id: str,
    user: Optional[AuthenticatedUser],
    confirmed: bool = False,
) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=confirmed)
    labels = args.get("target_labels") or ([args["target_label"]] if args.get("target_label") else ["storage tank"])
    cleaning_mode = str(args.get("cleaning_mode") or "python_morph")

    if not confirmed:
        return ToolExecutionResult(
            tool_name="detect_objects",
            status="confirmation_required",
            factual_basis="assistant_action_gate",
            summary=(
                f"Running GroundingDINO + SAM + RemoteCLIP inference for {labels} on AOI '{target_aoi}' "
                f"({cleaning_mode}) acquires the 4 GB RTX 3050 GPU lock and may take 30-180s if not cached. Confirm to start."
            ),
            data={"pending_args": {"aoi_id": target_aoi, "target_labels": labels, "cleaning_mode": cleaning_mode}},
        )

    job = dispatch_background_job(
        job_type="vlm_detection",
        aoi_id=target_aoi,
        project_id="proj_terrasql_demo",
        user_id=user.id if user else None,
        queue_name="gpu",
        params={"aoi_ids": [target_aoi], "target_labels": labels, "cleaning_mode": cleaning_mode},
        celery_task_name="src.workers.tasks.run_vlm_detection_task",
        embedded_fn=lambda jid: run_detection_job(
            job_id=jid,
            aoi_ids=[target_aoi],
            target_labels=list(labels),
            cleaning_mode=cleaning_mode,
        ),
    )
    return ToolExecutionResult(
        tool_name="detect_objects",
        factual_basis="gpu_job_dispatched",
        summary=f"Queued asynchronous vision detection job {job['id']} for {labels} on '{target_aoi}'.",
        data={"job": job},
    )


def tool_filter_features(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    cls_lbl = args.get("class_label")
    min_area = float(args.get("min_area_sqm") or 0.0)
    min_conf = float(args.get("min_confidence") or 0.0)
    lim = max(1, min(int(args.get("limit") or 200), 500))

    clauses = ["aoi_id = :aoi", "area_sqm >= :min_area", "confidence >= :min_conf"]
    params: Dict[str, Any] = {"aoi": target_aoi, "min_area": min_area, "min_conf": min_conf, "lim": lim}
    if cls_lbl:
        clauses.append("LOWER(class_label) = :cls")
        params["cls"] = str(cls_lbl).strip().lower()

    ro = get_readonly_engine()
    sql_str = f"""
        SELECT id, class_label, confidence, area_sqm, cleaning_mode, ST_AsGeoJSON(geom_4326) AS geojson
        FROM vlm_extracted_features
        WHERE {' AND '.join(clauses)}
        ORDER BY area_sqm DESC
        LIMIT :lim
    """
    with ro.connect() as conn:
        rows = conn.execute(text(sql_str), params).fetchall()

    feats = []
    tab_rows = []
    for r in rows:
        tab_rows.append({
            "id": r.id,
            "class_label": r.class_label,
            "confidence": round(float(r.confidence), 4),
            "area_sqm": round(float(r.area_sqm), 2),
            "cleaning_mode": r.cleaning_mode,
        })
        if r.geojson:
            feats.append({"type": "Feature", "id": r.id, "geometry": json.loads(r.geojson), "properties": tab_rows[-1]})

    return ToolExecutionResult(
        tool_name="filter_features",
        summary=f"Filtered {len(feats)} extracted features in '{target_aoi}' matching area >= {min_area} m^2 and confidence >= {min_conf:.2f}.",
        data={"row_count": len(tab_rows), "columns": ["id", "class_label", "confidence", "area_sqm", "cleaning_mode"], "rows": tab_rows},
        geojson={"type": "FeatureCollection", "features": feats},
        sql=sql_str.strip(),
        map_action={"type": "highlight_geojson"},
    )


def tool_query_spatial_database(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    accessible = get_accessible_aoi_ids(user)
    q = str(args.get("query") or "")
    orch = GeoAgentOrchestrator()
    resp = orch.execute(
        user_query=q,
        aoi_id=target_aoi,
        cleaning_mode=str(args.get("cleaning_mode") or "python_morph"),
        allowed_aoi_ids=accessible,
        allow_extraction=can_write_aoi(target_aoi, user),
    )
    summary = (
        f"Computed scalar result: {resp.scalar_result}."
        if resp.scalar_result is not None
        else f"Executed spatial SQL and returned {resp.row_count} matching row(s) in {resp.total_latency_ms:.0f} ms."
    )
    return ToolExecutionResult(
        tool_name="query_spatial_database",
        status="error" if (resp.guard_error or resp.execution_error) else "ok",
        summary=resp.guard_error or resp.execution_error or summary,
        data=resp.model_dump(),
        geojson=resp.geojson,
        sql=resp.sql,
        map_action={"type": "highlight_geojson"} if resp.geojson.get("features") else None,
        warnings=resp.warnings,
    )


def tool_create_buffer(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    src_table = _safe_layer_table(str(args.get("source_layer") or "osm_waterways"))
    dist_m = max(1.0, min(float(args.get("distance_meters") or 200.0), 10000.0))

    ro = get_readonly_engine()
    with ro.connect() as conn:
        utm_epsg = conn.execute(text("SELECT utm_epsg FROM aois WHERE aoi_id = :aoi;"), {"aoi": target_aoi}).scalar()
        if not utm_epsg:
            return ToolExecutionResult(tool_name="create_buffer", status="error", summary=f"AOI '{target_aoi}' not found.")
        sql_str = f"""
            SELECT id, ST_Area(ST_Buffer(geom_utm, :dist)) AS buffer_area_sqm,
                   ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_Buffer(geom_utm, :dist), :epsg), 4326)) AS geojson
            FROM {src_table}
            WHERE aoi_id = :aoi
            LIMIT 100
        """
        rows = conn.execute(text(sql_str), {"dist": dist_m, "epsg": int(utm_epsg), "aoi": target_aoi}).fetchall()

    feats = [
        {"type": "Feature", "geometry": json.loads(r.geojson), "properties": {"source_id": r.id, "buffer_meters": dist_m, "buffer_area_sqm": round(float(r.buffer_area_sqm), 2)}}
        for r in rows if r.geojson
    ]
    return ToolExecutionResult(
        tool_name="create_buffer",
        summary=f"Generated {len(feats)} UTM buffer zone(s) ({dist_m:.0f}m) around {src_table} in EPSG:{utm_epsg}.",
        data={"row_count": len(feats), "distance_meters": dist_m, "utm_epsg": int(utm_epsg)},
        geojson={"type": "FeatureCollection", "features": feats},
        sql=sql_str.strip(),
        map_action={"type": "highlight_geojson"},
    )


def tool_calculate_area(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    ro = get_readonly_engine()
    with ro.connect() as conn:
        stats = conn.execute(
            text(
                """
                SELECT class_label, COUNT(*) AS cnt,
                       ROUND(SUM(area_sqm)::numeric, 2) AS total_area_sqm,
                       ROUND(AVG(area_sqm)::numeric, 2) AS mean_area_sqm,
                       ROUND(MAX(area_sqm)::numeric, 2) AS max_area_sqm
                FROM vlm_extracted_features
                WHERE aoi_id = :aoi
                GROUP BY class_label;
                """
            ),
            {"aoi": target_aoi},
        ).fetchall()
    rows = [
        {"class_label": r.class_label, "count": int(r.cnt), "total_area_sqm": float(r.total_area_sqm), "mean_area_sqm": float(r.mean_area_sqm), "max_area_sqm": float(r.max_area_sqm)}
        for r in stats
    ]
    return ToolExecutionResult(
        tool_name="calculate_area",
        summary=f"Computed UTM area breakdown across {len(rows)} extracted feature class(es) in '{target_aoi}'.",
        data={"rows": rows, "columns": ["class_label", "count", "total_area_sqm", "mean_area_sqm", "max_area_sqm"]},
    )


def tool_calculate_distance_or_nearest(
    tool_name: str,
    args: Dict[str, Any],
    aoi_id: str,
    user: Optional[AuthenticatedUser],
) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    ref_table = _safe_layer_table(str(args.get("reference_layer") or "osm_waterways"))
    lim = max(1, min(int(args.get("limit") or 15), 100))

    ro = get_readonly_engine()
    sql_str = f"""
        SELECT v.id, v.class_label,
               ROUND(MIN(ST_Distance(v.geom_utm, r.geom_utm))::numeric, 2) AS nearest_distance_m,
               ST_AsGeoJSON(v.geom_4326) AS geojson
        FROM vlm_extracted_features v
        JOIN {ref_table} r ON v.aoi_id = r.aoi_id
        WHERE v.aoi_id = :aoi
        GROUP BY v.id, v.class_label, v.geom_4326
        ORDER BY nearest_distance_m ASC
        LIMIT :lim
    """
    with ro.connect() as conn:
        rows = conn.execute(text(sql_str), {"aoi": target_aoi, "lim": lim}).fetchall()
    feats = []
    tab_rows = []
    for r in rows:
        d = {"id": r.id, "class_label": r.class_label, "nearest_distance_m": float(r.nearest_distance_m)}
        tab_rows.append(d)
        if r.geojson:
            feats.append({"type": "Feature", "id": r.id, "geometry": json.loads(r.geojson), "properties": d})
    avg_dist = round(sum(x["nearest_distance_m"] for x in tab_rows) / len(tab_rows), 2) if tab_rows else None
    return ToolExecutionResult(
        tool_name=tool_name,
        summary=(
            f"Computed metric distance to nearest {ref_table} for top {len(tab_rows)} feature(s) (mean nearest: {avg_dist} m)."
            if tab_rows
            else f"No matching pairs found between extracted features and {ref_table} in '{target_aoi}'."
        ),
        data={"rows": tab_rows, "columns": ["id", "class_label", "nearest_distance_m"], "mean_nearest_m": avg_dist},
        geojson={"type": "FeatureCollection", "features": feats},
        sql=sql_str.strip(),
        map_action={"type": "highlight_geojson"} if feats else None,
    )


def tool_intersect_layers(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    layer_a = _safe_layer_table(str(args.get("layer_a") or "vlm_extracted_features"))
    layer_b = _safe_layer_table(str(args.get("layer_b") or "osm_buildings"))
    ro = get_readonly_engine()
    sql_str = f"""
        SELECT DISTINCT a.id, ST_AsGeoJSON(a.geom_4326) AS geojson
        FROM {layer_a} a
        JOIN {layer_b} b ON a.aoi_id = b.aoi_id
        WHERE a.aoi_id = :aoi AND ST_Intersects(a.geom_utm, b.geom_utm)
        LIMIT 200
    """
    with ro.connect() as conn:
        rows = conn.execute(text(sql_str), {"aoi": target_aoi}).fetchall()
    feats = [
        {"type": "Feature", "id": r.id, "geometry": json.loads(r.geojson), "properties": {"id": r.id, "layer_a": layer_a, "intersects": layer_b}}
        for r in rows if r.geojson
    ]
    return ToolExecutionResult(
        tool_name="intersect_layers",
        summary=f"Found {len(feats)} feature(s) in {layer_a} intersecting {layer_b} inside '{target_aoi}'.",
        data={"count": len(feats)},
        geojson={"type": "FeatureCollection", "features": feats},
        sql=sql_str.strip(),
        map_action={"type": "highlight_geojson"} if feats else None,
    )


def tool_compare_imagery(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    ro = get_readonly_engine()
    with ro.connect() as conn:
        scenes = conn.execute(
            text(
                """
                SELECT id, provider, collection_name, item_id, acquired_at, cloud_cover, gsd_meters, band_names, is_active
                FROM imagery_assets
                WHERE aoi_id = :aoi
                ORDER BY is_active DESC, acquired_at DESC NULLS LAST;
                """
            ),
            {"aoi": target_aoi},
        ).fetchall()
    items = [
        {
            "id": s.id,
            "provider": s.provider,
            "collection": s.collection_name,
            "item_id": s.item_id,
            "acquired_at": s.acquired_at.isoformat() if s.acquired_at else None,
            "cloud_cover": s.cloud_cover,
            "gsd_meters": s.gsd_meters,
            "band_names": s.band_names or [],
            "is_active": bool(s.is_active),
        }
        for s in scenes
    ]
    has_nir = any("nir" in str(b).lower() or "b08" in str(b).lower() for it in items for b in it["band_names"])
    return ToolExecutionResult(
        tool_name="compare_imagery",
        summary=(
            f"Found {len(items)} imagery scene(s) for '{target_aoi}'. Multispectral NIR available: {has_nir}."
            if len(items) > 0
            else f"No imagery assets currently linked to '{target_aoi}'."
        ),
        data={"scenes": items, "multispectral_nir_available": has_nir},
    )


def tool_generate_statistics(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    return tool_calculate_area(args, aoi_id, user)


def tool_fly_to_location(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    lon = args.get("lon")
    lat = args.get("lat")
    height = float(args.get("height") or 2600.0)
    if lon is None or lat is None:
        ro = get_readonly_engine()
        with ro.connect() as conn:
            pt = conn.execute(
                text("SELECT ST_X(ST_Centroid(bbox_4326)), ST_Y(ST_Centroid(bbox_4326)) FROM aois WHERE aoi_id = :aoi;"),
                {"aoi": target_aoi},
            ).fetchone()
        if pt and pt[0] is not None:
            lon, lat = float(pt[0]), float(pt[1])
    if lon is None or lat is None:
        return ToolExecutionResult(tool_name="fly_to_location", status="error", summary="Could not resolve target coordinates.")
    return ToolExecutionResult(
        tool_name="fly_to_location",
        factual_basis="ui_camera_action",
        summary=f"Moving 3D camera to ({float(lat):.5f} deg, {float(lon):.5f} deg).",
        map_action={"type": "fly_to", "lon": float(lon), "lat": float(lat), "height": height},
    )


def tool_export_results(args: Dict[str, Any], aoi_id: str, user: Optional[AuthenticatedUser]) -> ToolExecutionResult:
    target_aoi = str(args.get("aoi_id") or aoi_id)
    check_aoi_access(target_aoi, user, require_write=False)
    url = f"/api/export/gpkg/{target_aoi}"
    return ToolExecutionResult(
        tool_name="export_results",
        factual_basis="export_endpoint",
        summary=f"OGC GeoPackage export for '{target_aoi}' is ready for download.",
        data={"download_url": url, "format": "gpkg"},
    )


def execute_validated_tool(
    tool_name: str,
    args: Dict[str, Any],
    aoi_id: str,
    user: Optional[AuthenticatedUser],
    confirmed: bool = False,
) -> ToolExecutionResult:
    """Dispatch ONLY allowlisted, validated typed GIS tools (zero eval/shell/unrestricted SQL)."""
    name = (tool_name or "").strip().lower()
    if name == "search_location":
        return tool_search_location(args, aoi_id, user)
    if name == "create_aoi":
        return tool_create_aoi(args, aoi_id, user, confirmed=confirmed)
    if name == "list_layers":
        return tool_list_layers(args, aoi_id, user)
    if name == "detect_objects":
        return tool_detect_objects(args, aoi_id, user, confirmed=confirmed)
    if name == "filter_features":
        return tool_filter_features(args, aoi_id, user)
    if name == "query_spatial_database":
        return tool_query_spatial_database(args, aoi_id, user)
    if name == "create_buffer":
        return tool_create_buffer(args, aoi_id, user)
    if name == "calculate_area":
        return tool_calculate_area(args, aoi_id, user)
    if name in ("calculate_distance", "find_nearest_features"):
        return tool_calculate_distance_or_nearest(name, args, aoi_id, user)
    if name == "intersect_layers":
        return tool_intersect_layers(args, aoi_id, user)
    if name == "compare_imagery":
        return tool_compare_imagery(args, aoi_id, user)
    if name == "generate_statistics":
        return tool_generate_statistics(args, aoi_id, user)
    if name == "highlight_features":
        return tool_filter_features(args, aoi_id, user)
    if name == "fly_to_location":
        return tool_fly_to_location(args, aoi_id, user)
    if name == "export_results":
        return tool_export_results(args, aoi_id, user)
    return ToolExecutionResult(
        tool_name=name,
        status="error",
        summary=f"Tool '{tool_name}' is not in the approved TerraSQL GIS tool catalog.",
    )
