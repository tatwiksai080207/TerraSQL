from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from shapely.geometry import shape
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.api.deps import record_audit_log
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_current_user, get_optional_user
from src.ingestion.validators import flatten_shapely_geometry
from src.topology.python_cleaner import count_vertices
from src.vision.cache_utils import normalize_class_label

router = APIRouter(prefix="/api/v2/features", tags=["Feature Review & Manual Editing"])


class CreateFeatureRequest(BaseModel):
    class_label: str = Field(..., min_length=1, max_length=80)
    geometry: Dict[str, Any]
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    review_status: str = Field(default="approved", pattern="^(pending|approved|rejected)$")


class UpdateFeatureRequest(BaseModel):
    class_label: Optional[str] = Field(default=None, min_length=1, max_length=80)
    review_status: Optional[str] = Field(default=None, pattern="^(pending|approved|rejected)$")
    geometry: Optional[Dict[str, Any]] = None


@router.get("/{aoi_id}")
def list_aoi_features(
    aoi_id: str,
    class_label: Optional[str] = Query(default=None),
    review_status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """List extracted VLM features with crop metadata, provenance, and review status."""
    check_aoi_access(aoi_id, user, require_write=False)
    clauses = ["aoi_id = :aoi"]
    params: Dict[str, Any] = {"aoi": aoi_id, "lim": limit, "off": offset}
    if class_label:
        clauses.append("LOWER(class_label) = :cls")
        params["cls"] = normalize_class_label(class_label) or class_label.strip().lower()
    if review_status:
        clauses.append("review_status = :rs")
        params["rs"] = review_status.strip().lower()

    where_sql = " AND ".join(clauses)
    eng = get_admin_engine()
    with eng.connect() as conn:
        total = conn.execute(
            text(f"SELECT count(*) FROM vlm_extracted_features WHERE {where_sql};"),
            params,
        ).scalar() or 0
        rows = conn.execute(
            text(
                f"""
                SELECT id, aoi_id, class_label, extraction_mode, cleaning_mode, confidence,
                       remoteclip_prob, gdino_score, sam_iou, bbox_xyxy, crop_path,
                       review_status, edited_by, area_sqm, vertex_count, imagery_id, job_id,
                       ST_AsGeoJSON(geom_4326) AS geojson,
                       ST_X(ST_Centroid(geom_4326)) AS center_lon,
                       ST_Y(ST_Centroid(geom_4326)) AS center_lat
                FROM vlm_extracted_features
                WHERE {where_sql}
                ORDER BY confidence DESC, id ASC
                LIMIT :lim OFFSET :off;
                """
            ),
            params,
        ).fetchall()

    return {
        "aoi_id": aoi_id,
        "total": int(total),
        "features": [
            {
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
                "edited_by": r.edited_by,
                "area_sqm": r.area_sqm,
                "vertex_count": r.vertex_count,
                "imagery_id": r.imagery_id,
                "job_id": r.job_id,
                "center": [float(r.center_lon), float(r.center_lat)]
                if r.center_lon is not None and r.center_lat is not None
                else None,
                "geometry": json.loads(r.geojson) if r.geojson else None,
            }
            for r in rows
        ],
    }


@router.post("/{aoi_id}", status_code=status.HTTP_201_CREATED)
def add_manual_feature(
    aoi_id: str,
    payload: CreateFeatureRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Manually add a vector polygon feature into vlm_extracted_features for an AOI."""
    check_aoi_access(aoi_id, user, require_write=True)
    geom = flatten_shapely_geometry(shape(payload.geometry))
    if geom is None or geom.geom_type not in ("Polygon", "MultiPolygon"):
        raise HTTPException(status_code=400, detail="Feature geometry must be a valid Polygon or MultiPolygon.")

    norm_label = normalize_class_label(payload.class_label) or payload.class_label.strip().lower()
    v_cnt = count_vertices(geom)
    eng = get_admin_engine()
    with eng.begin() as conn:
        utm_epsg = conn.execute(text("SELECT utm_epsg FROM aois WHERE aoi_id = :aoi;"), {"aoi": aoi_id}).scalar()
        if not utm_epsg:
            raise HTTPException(status_code=404, detail=f"AOI '{aoi_id}' not found.")

        inserted_id = conn.execute(
            text(
                """
                INSERT INTO vlm_extracted_features (
                    aoi_id, class_label, extraction_mode, cleaning_mode, confidence,
                    review_status, edited_by, area_sqm, vertex_count, is_valid_geom,
                    geom_utm, geom_4326
                ) VALUES (
                    :aoi, :lbl, 'manual_digitize', 'manual', :conf,
                    :rs, :uid,
                    ST_Area(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg)),
                    :vcnt, TRUE,
                    ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg), 0)), 3)),
                    ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326)), 3))
                )
                RETURNING id;
                """
            ),
            {
                "aoi": aoi_id,
                "lbl": norm_label,
                "conf": payload.confidence,
                "rs": payload.review_status,
                "uid": user.username,
                "epsg": int(utm_epsg),
                "vcnt": v_cnt,
                "wkt": geom.wkt,
            },
        ).scalar()

    record_audit_log(action="feature.manual_add", user_id=user.id, aoi_id=aoi_id, detail=f"id={inserted_id}", request=request)
    return {"status": "created", "feature_id": int(inserted_id)}


@router.patch("/{feature_id}")
def update_feature(
    feature_id: int,
    payload: UpdateFeatureRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Update a detected feature's review status, label, or polygon geometry."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        row = conn.execute(
            text(
                """
                SELECT f.id, f.aoi_id, a.utm_epsg
                FROM vlm_extracted_features f
                JOIN aois a ON f.aoi_id = a.aoi_id
                WHERE f.id = :fid;
                """
            ),
            {"fid": feature_id},
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Feature {feature_id} not found.")
        check_aoi_access(row.aoi_id, user, require_write=True)

        if payload.class_label is not None:
            norm = normalize_class_label(payload.class_label) or payload.class_label.strip().lower()
            conn.execute(
                text("UPDATE vlm_extracted_features SET class_label = :lbl, edited_by = :u WHERE id = :fid;"),
                {"lbl": norm, "u": user.username, "fid": feature_id},
            )
        if payload.review_status is not None:
            conn.execute(
                text("UPDATE vlm_extracted_features SET review_status = :rs, edited_by = :u WHERE id = :fid;"),
                {"rs": payload.review_status, "u": user.username, "fid": feature_id},
            )
        if payload.geometry is not None:
            geom = flatten_shapely_geometry(shape(payload.geometry))
            if geom is None or geom.geom_type not in ("Polygon", "MultiPolygon"):
                raise HTTPException(status_code=400, detail="Edited geometry must be a valid Polygon or MultiPolygon.")
            conn.execute(
                text(
                    """
                    UPDATE vlm_extracted_features
                    SET geom_4326 = ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326)), 3)),
                        geom_utm = ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg), 0)), 3)),
                        area_sqm = ST_Area(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), :epsg)),
                        vertex_count = :vcnt,
                        edited_by = :u
                    WHERE id = :fid;
                    """
                ),
                {
                    "wkt": geom.wkt,
                    "epsg": int(row.utm_epsg),
                    "vcnt": count_vertices(geom),
                    "u": user.username,
                    "fid": feature_id,
                },
            )

    record_audit_log(action="feature.update", user_id=user.id, aoi_id=row.aoi_id, detail=f"id={feature_id}", request=request)
    return {"status": "updated", "feature_id": feature_id}


@router.delete("/{feature_id}")
def delete_feature(
    feature_id: int,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Delete an individual false positive polygon from vlm_extracted_features."""
    eng = get_admin_engine()
    with eng.begin() as conn:
        row = conn.execute(
            text("SELECT id, aoi_id FROM vlm_extracted_features WHERE id = :fid;"),
            {"fid": feature_id},
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Feature {feature_id} not found.")
        check_aoi_access(row.aoi_id, user, require_write=True)
        conn.execute(text("DELETE FROM vlm_extracted_features WHERE id = :fid;"), {"fid": feature_id})

    record_audit_log(action="feature.delete", user_id=user.id, aoi_id=row.aoi_id, detail=f"id={feature_id}", request=request)
    return {"status": "deleted", "feature_id": feature_id}


@router.post("/{aoi_id}/deduplicate")
def deduplicate_overlapping_features(
    aoi_id: str,
    request: Request,
    overlap_threshold: float = Query(default=0.7, ge=0.3, le=0.99),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Remove duplicate heavily overlapping polygons keeping the higher-confidence instance."""
    check_aoi_access(aoi_id, user, require_write=True)
    eng = get_admin_engine()
    with eng.begin() as conn:
        res = conn.execute(
            text(
                """
                DELETE FROM vlm_extracted_features a
                USING vlm_extracted_features b
                WHERE a.aoi_id = :aoi
                  AND b.aoi_id = :aoi
                  AND LOWER(a.class_label) = LOWER(b.class_label)
                  AND a.id <> b.id
                  AND (a.confidence < b.confidence OR (a.confidence = b.confidence AND a.id > b.id))
                  AND ST_Intersects(a.geom_utm, b.geom_utm)
                  AND (ST_Area(ST_Intersection(a.geom_utm, b.geom_utm)) / GREATEST(LEAST(ST_Area(a.geom_utm), ST_Area(b.geom_utm)), 1e-6)) >= :thr;
                """
            ),
            {"aoi": aoi_id, "thr": overlap_threshold},
        )
    removed = int(res.rowcount or 0)
    record_audit_log(action="feature.deduplicate", user_id=user.id, aoi_id=aoi_id, detail=f"removed={removed}", request=request)
    return {"status": "deduplicated", "aoi_id": aoi_id, "removed_count": removed}
