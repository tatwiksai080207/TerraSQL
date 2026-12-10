from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import shape
from sqlalchemy import text

from db.connection import get_admin_engine
from src.config import settings
from src.ingestion.crs_utils import get_utm_epsg
from src.ingestion.osm_loader import ingest_osm_layers
from src.ingestion.stac_search import download_stac_scene_to_geotiff
from src.ingestion.validators import (
    UploadValidationError,
    parse_aoi_polygon_geojson,
    validate_aoi_bbox,
    validate_geotiff_upload,
    validate_vector_upload,
)
from src.workers.job_store import complete_job, fail_job, is_job_cancelled, update_job_progress


class AOIConflictError(ValueError):
    """The requested AOI identifier already exists."""


def create_aoi_record_pending(
    aoi_id: str,
    name: str,
    bbox_4326: Optional[List[float]] = None,
    geometry_geojson: Optional[Dict[str, Any]] = None,
    project_id: Optional[str] = "proj_terrasql_demo",
    owner_id: Optional[str] = None,
    source_type: str = "stac_auto",
) -> Dict[str, Any]:
    """Validate bounds/geometry, compute UTM EPSG, and register AOI in 'ingesting' state."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,64}", aoi_id):
        raise UploadValidationError("AOI ID must be 3–64 letters, digits, underscores or hyphens.")
    if not name.strip() or len(name) > 160:
        raise UploadValidationError("AOI name must be 1–160 characters.")
    if geometry_geojson is not None:
        norm_geom, validated_bbox, area_sqkm = parse_aoi_polygon_geojson(geometry_geojson)
        wkt_4326 = shape(norm_geom).wkt
    elif bbox_4326 is not None:
        validated_bbox, area_sqkm = validate_aoi_bbox(bbox_4326)
        min_lon, min_lat, max_lon, max_lat = validated_bbox
        wkt_4326 = (
            f"POLYGON(({min_lon} {min_lat}, {max_lon} {min_lat}, "
            f"{max_lon} {max_lat}, {min_lon} {max_lat}, {min_lon} {min_lat}))"
        )
    else:
        raise UploadValidationError("Either bbox or geometry GeoJSON must be provided.")

    min_lon, min_lat, max_lon, max_lat = validated_bbox
    utm_epsg = get_utm_epsg((min_lon + max_lon) / 2.0, (min_lat + max_lat) / 2.0)

    eng = get_admin_engine()
    with eng.begin() as conn:
        inserted = conn.execute(
            text(
                """
                INSERT INTO aois (aoi_id, name, source_type, raster_path, gsd_meters, utm_epsg,
                                  project_id, owner_id, status, ingestion_error, metadata_json,
                                  bbox_utm, bbox_4326)
                VALUES (
                    :aoi_id, :name, :source_type, '', 10.0, :utm_epsg,
                    :project_id, :owner_id, 'ingesting', NULL, CAST(:meta AS jsonb),
                    ST_SetSRID(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :utm_epsg), 0),
                    ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326)
                )
                ON CONFLICT (aoi_id) DO NOTHING
                RETURNING aoi_id;
                """
            ),
            {
                "aoi_id": aoi_id,
                "name": name,
                "source_type": source_type,
                "utm_epsg": utm_epsg,
                "project_id": project_id or "proj_terrasql_demo",
                "owner_id": owner_id,
                "meta": json.dumps({"area_sqkm": area_sqkm}),
                "wkt": wkt_4326,
            },
        ).scalar()
        if inserted is None:
            raise AOIConflictError(f"AOI '{aoi_id}' already exists.")

    return {
        "aoi_id": aoi_id,
        "utm_epsg": utm_epsg,
        "bbox_4326": list(validated_bbox),
        "area_sqkm": area_sqkm,
    }


def run_aoi_ingestion_job(
    job_id: str,
    aoi_id: str,
    bbox_4326: Tuple[float, float, float, float],
    utm_epsg: int,
    imagery_source: str = "stac_auto",
    stac_collection: Optional[str] = None,
    stac_item_id: Optional[str] = None,
    max_cloud_cover: float = 35.0,
    ingest_osm: bool = True,
    project_id: Optional[str] = "proj_terrasql_demo",
) -> None:
    """Execute complete multi-step global AOI ingestion cleanly inside background job."""
    eng = get_admin_engine()
    warnings: List[str] = []
    osm_counts: Dict[str, Any] = {"waterways": 0, "roads": 0, "buildings": 0}
    imagery_meta: Optional[Dict[str, Any]] = None

    try:
        update_job_progress(job_id, "osm_ingestion", 20.0, status="running")
        if is_job_cancelled(job_id):
            return

        if ingest_osm:
            osm_counts = ingest_osm_layers(aoi_id=aoi_id, bbox_4326=bbox_4326, utm_epsg=utm_epsg)
            if osm_counts.get("errors"):
                warnings.extend([f"OSM warning: {e}" for e in osm_counts["errors"]])

        update_job_progress(job_id, "imagery_retrieval", 60.0, status="running")
        if is_job_cancelled(job_id):
            return

        out_tif = Path(settings.DATA_DIR) / "aois" / f"{aoi_id}.tif"
        if imagery_source in ("stac_auto", "stac_naip", "stac_sentinel2"):
            collections_order = (
                ["naip"]
                if imagery_source == "stac_naip"
                else ["sentinel-2-l2a"]
                if imagery_source == "stac_sentinel2"
                else ([stac_collection] if stac_collection else ["naip", "sentinel-2-l2a"])
            )
            last_err: Optional[str] = None
            for col in collections_order:
                try:
                    imagery_meta = download_stac_scene_to_geotiff(
                        bbox_4326=bbox_4326,
                        output_path=out_tif,
                        collection=col,
                        item_id=stac_item_id if stac_collection == col else None,
                        target_epsg=utm_epsg,
                        max_cloud_cover=max_cloud_cover,
                    )
                    break
                except Exception as exc:
                    last_err = f"{col}: {exc}"

            if imagery_meta is None and last_err:
                if imagery_source in ("stac_naip", "stac_sentinel2"):
                    err_msg = f"Requested STAC imagery retrieval failed ({last_err})."
                    with eng.begin() as conn:
                        conn.execute(
                            text("UPDATE aois SET status = 'failed', ingestion_error = :err WHERE aoi_id = :aoi;"),
                            {"aoi": aoi_id, "err": err_msg},
                        )
                    fail_job(job_id, err_msg)
                    return {"aoi_id": aoi_id, "status": "failed", "error": err_msg}
                warnings.append(f"STAC imagery unavailable ({last_err}). Registered OSM vectors cleanly.")

        update_job_progress(job_id, "finalizing_catalog", 90.0, status="running")
        if imagery_meta is not None:
            img_id = f"img_{aoi_id}_{uuid.uuid4().hex[:8]}"
            with eng.begin() as conn:
                conn.execute(
                    text("UPDATE imagery_assets SET is_active = FALSE WHERE aoi_id = :aoi;"),
                    {"aoi": aoi_id},
                )
                min_lon, min_lat, max_lon, max_lat = bbox_4326
                wkt_box = (
                    f"POLYGON(({min_lon} {min_lat}, {max_lon} {min_lat}, "
                    f"{max_lon} {max_lat}, {min_lon} {max_lat}, {min_lon} {min_lat}))"
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO imagery_assets (
                            id, aoi_id, project_id, provider, collection_name, item_id,
                            acquired_at, cloud_cover, gsd_meters, band_names, crs_epsg,
                            file_path, bbox_4326, metadata_json, is_active
                        )
                        VALUES (
                            :id, :aoi, :pid, 'planetary_computer_stac', :col, :item_id,
                            :acq, :cc, :gsd, CAST(:bands AS jsonb), :epsg,
                            :fpath, ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326),
                            CAST(:meta AS jsonb), TRUE
                        );
                        """
                    ),
                    {
                        "id": img_id,
                        "aoi": aoi_id,
                        "pid": project_id or "proj_terrasql_demo",
                        "col": imagery_meta["collection"],
                        "item_id": imagery_meta["item_id"],
                        "acq": imagery_meta.get("acquired_at"),
                        "cc": imagery_meta.get("cloud_cover"),
                        "gsd": imagery_meta["gsd_meters"],
                        "bands": json.dumps(imagery_meta["band_names"]),
                        "epsg": imagery_meta["utm_epsg"],
                        "fpath": imagery_meta["file_path"],
                        "wkt": wkt_box,
                        "meta": json.dumps({"warnings": warnings}),
                    },
                )
                conn.execute(
                    text(
                        """
                        UPDATE aois
                        SET status = 'ready',
                            source_type = :src,
                            raster_path = :rpath,
                            gsd_meters = :gsd,
                            imagery_id = :img_id,
                            ingestion_error = NULL
                        WHERE aoi_id = :aoi;
                        """
                    ),
                    {
                        "src": imagery_meta["collection"],
                        "rpath": imagery_meta["file_path"],
                        "gsd": imagery_meta["gsd_meters"],
                        "img_id": img_id,
                        "aoi": aoi_id,
                    },
                )
        else:
            with eng.begin() as conn:
                conn.execute(
                    text("UPDATE aois SET status = 'ready', ingestion_error = :warn WHERE aoi_id = :aoi;"),
                    {"aoi": aoi_id, "warn": "; ".join(warnings) if warnings else None},
                )

        complete_job(
            job_id,
            {
                "aoi_id": aoi_id,
                "utm_epsg": utm_epsg,
                "osm_counts": {k: osm_counts.get(k, 0) for k in ("waterways", "roads", "buildings")},
                "imagery": imagery_meta,
                "warnings": warnings,
            },
        )
    except Exception as exc:
        with eng.begin() as conn:
            conn.execute(
                text("UPDATE aois SET status = 'error', ingestion_error = :err WHERE aoi_id = :aoi;"),
                {"aoi": aoi_id, "err": str(exc)[:1000]},
            )
        fail_job(job_id, str(exc))
        raise


def register_uploaded_geotiff(
    aoi_id: str,
    file_path: Path,
    project_id: Optional[str] = "proj_terrasql_demo",
) -> Dict[str, Any]:
    """Validate an uploaded GeoTIFF, attach to imagery_assets, and update AOI provenance."""
    import rasterio as _rio
    meta = validate_geotiff_upload(file_path, enforce_aoi_quota=True)
    img_id = f"img_{aoi_id}_{uuid.uuid4().hex[:8]}"
    min_lon, min_lat, max_lon, max_lat = meta["bbox_4326"]
    wkt_box = (
        f"POLYGON(({min_lon} {min_lat}, {max_lon} {min_lat}, "
        f"{max_lon} {max_lat}, {min_lon} {max_lat}, {min_lon} {min_lat}))"
    )
    with _rio.open(file_path) as src:
        band_labels = [
            "Alpha" if color.name == "alpha" else (
                (description or "").strip()
                or (color.name.title() if color.name != "undefined" else f"Band {index}")
            )
            for index, (description, color) in enumerate(zip(src.descriptions, src.colorinterp), start=1)
        ]

    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(text("UPDATE imagery_assets SET is_active = FALSE WHERE aoi_id = :aoi;"), {"aoi": aoi_id})
        conn.execute(
            text(
                """
                INSERT INTO imagery_assets (
                    id, aoi_id, project_id, provider, collection_name, item_id,
                    gsd_meters, band_names, crs_epsg, file_path, bbox_4326, metadata_json, is_active
                )
                VALUES (
                    :id, :aoi, :pid, 'user_upload_geotiff', 'local_upload', :fname,
                    :gsd, CAST(:bands AS jsonb), :epsg, :fpath,
                    ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326),
                    CAST(:meta AS jsonb), TRUE
                );
                """
            ),
            {
                "id": img_id,
                "aoi": aoi_id,
                "pid": project_id or "proj_terrasql_demo",
                "fname": file_path.name,
                "gsd": meta["resolution_m"],
                "bands": json.dumps(band_labels),
                "epsg": meta["epsg"] or 4326,
                "fpath": str(file_path),
                "wkt": wkt_box,
                "meta": json.dumps(meta),
            },
        )
        conn.execute(
            text(
                """
                UPDATE aois
                SET source_type = 'user_upload',
                    raster_path = :fpath,
                    gsd_meters = :gsd,
                    imagery_id = :img_id,
                    status = 'ready'
                WHERE aoi_id = :aoi;
                """
            ),
            {"fpath": str(file_path), "gsd": meta["resolution_m"], "img_id": img_id, "aoi": aoi_id},
        )
    return {"imagery_id": img_id, "metadata": meta, "band_names": band_labels}


def ingest_uploaded_vector_to_layer(
    aoi_id: str,
    file_path: Path,
    layer_name: str,
    project_id: Optional[str] = "proj_terrasql_demo",
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate GeoJSON/KML/GPKG/Shapefile ZIP and store as persistent custom GIS layer."""
    parsed = validate_vector_upload(file_path)
    layer_id = f"lyr_{uuid.uuid4().hex[:10]}"
    eng = get_admin_engine()

    with eng.begin() as conn:
        utm_epsg = conn.execute(
            text("SELECT utm_epsg FROM aois WHERE aoi_id = :aoi;"),
            {"aoi": aoi_id},
        ).scalar()
        if not utm_epsg:
            b = parsed["bbox_4326"]
            utm_epsg = get_utm_epsg((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)

        conn.execute(
            text(
                """
                INSERT INTO gis_layers (
                    id, project_id, aoi_id, name, layer_type, source_table, style_json,
                    z_index, visible, opacity, group_name, metadata_json, created_by
                )
                VALUES (
                    :id, :pid, :aoi, :name, 'uploaded_vector', 'spatial_analysis_features',
                    '{"stroke": "#a855f7", "fill": "#a855f7", "fillOpacity": 0.35, "width": 2.0}'::jsonb,
                    30, TRUE, 0.85, 'Uploaded Vectors', CAST(:meta AS jsonb), :uid
                );
                """
            ),
            {
                "id": layer_id,
                "pid": project_id or "proj_terrasql_demo",
                "aoi": aoi_id,
                "name": layer_name,
                "meta": json.dumps({"geometry_types": parsed["geometry_types"], "source_file": file_path.name}),
                "uid": user_id,
            },
        )

        insert_feat = text(
            """
            INSERT INTO spatial_analysis_features (
                layer_id, aoi_id, operation_type, properties_json, area_sqm, perimeter_m,
                geom_utm, geom_4326
            )
            VALUES (
                :lid, :aoi, 'uploaded_vector', CAST(:props AS jsonb),
                ST_Area(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg)),
                ST_Perimeter(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg)),
                ST_SetSRID(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg), 0),
                ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326)
            );
            """
        )

        for feat in parsed["feature_collection"]["features"]:
            wkt_str = shape(feat["geometry"]).wkt
            conn.execute(
                insert_feat,
                {
                    "lid": layer_id,
                    "aoi": aoi_id,
                    "props": json.dumps(feat.get("properties") or {}),
                    "wkt": wkt_str,
                    "epsg": int(utm_epsg),
                },
            )

    return {
        "layer_id": layer_id,
        "name": layer_name,
        "feature_count": parsed["feature_count"],
        "geometry_types": parsed["geometry_types"],
    }
