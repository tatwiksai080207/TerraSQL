from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from db.connection import get_admin_engine, get_readonly_engine
from src.agent.association_miner import SpatialAssociationRuleMiner
from src.auth.dependencies import (
    AuthenticatedUser,
    check_aoi_access,
    get_accessible_aoi_ids,
    get_optional_user,
)
from src.workers.locks import get_gpu_lock_status

router = APIRouter(prefix="/api/v2/analytics", tags=["Analytics & Telemetry"])


@router.get("/{aoi_id}")
def get_aoi_analytics(
    aoi_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Compute real PostGIS spatial analytics, distributions, density, and pipeline latency metrics."""
    check_aoi_access(aoi_id, user, require_write=False)
    ro = get_readonly_engine()
    admin_eng = get_admin_engine()
    accessible = get_accessible_aoi_ids(user)

    with ro.connect() as conn:
        aoi = conn.execute(
            text(
                """
                SELECT aoi_id, name, utm_epsg, gsd_meters,
                       GREATEST(ST_Area(bbox_utm) / 1000000.0, 0.0001) AS area_sqkm
                FROM aois WHERE aoi_id = :aoi;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()
        if not aoi:
            raise HTTPException(status_code=404, detail=f"AOI '{aoi_id}' not found.")

        by_class = conn.execute(
            text(
                """
                SELECT class_label, cleaning_mode, COUNT(*) AS feature_count,
                       ROUND(SUM(area_sqm)::numeric, 2) AS total_area_sqm,
                       ROUND(AVG(area_sqm)::numeric, 2) AS mean_area_sqm,
                       ROUND(MIN(area_sqm)::numeric, 2) AS min_area_sqm,
                       ROUND(MAX(area_sqm)::numeric, 2) AS max_area_sqm,
                       ROUND(AVG(confidence)::numeric, 4) AS mean_confidence
                FROM vlm_extracted_features
                WHERE aoi_id = :aoi
                GROUP BY class_label, cleaning_mode
                ORDER BY feature_count DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

        conf_bins = conn.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE confidence < 0.25) AS b_0_25,
                    COUNT(*) FILTER (WHERE confidence >= 0.25 AND confidence < 0.50) AS b_25_50,
                    COUNT(*) FILTER (WHERE confidence >= 0.50 AND confidence < 0.75) AS b_50_75,
                    COUNT(*) FILTER (WHERE confidence >= 0.75) AS b_75_100
                FROM vlm_extracted_features WHERE aoi_id = :aoi;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()

        scatter_pts = conn.execute(
            text(
                """
                SELECT id, class_label, ROUND(area_sqm::numeric, 2) AS area_sqm,
                       ROUND(confidence::numeric, 4) AS confidence,
                       ST_X(ST_Centroid(geom_4326)) AS lon,
                       ST_Y(ST_Centroid(geom_4326)) AS lat
                FROM vlm_extracted_features
                WHERE aoi_id = :aoi
                ORDER BY area_sqm DESC LIMIT 300;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

        dist_bins = conn.execute(
            text(
                """
                WITH nearest_w AS (
                    SELECT v.id,
                           COALESCE((SELECT MIN(ST_Distance(v.geom_utm, w.geom_utm)) FROM osm_waterways w WHERE w.aoi_id = :aoi), -1.0) AS dw
                    FROM vlm_extracted_features v WHERE v.aoi_id = :aoi
                )
                SELECT
                    COUNT(*) FILTER (WHERE dw >= 0 AND dw <= 100) AS d_0_100,
                    COUNT(*) FILTER (WHERE dw > 100 AND dw <= 300) AS d_100_300,
                    COUNT(*) FILTER (WHERE dw > 300 AND dw <= 500) AS d_300_500,
                    COUNT(*) FILTER (WHERE dw > 500) AS d_gt_500,
                    COUNT(*) FILTER (WHERE dw < 0) AS no_waterways
                FROM nearest_w;
                """
            ),
            {"aoi": aoi_id},
        ).fetchone()

        cache_metrics = conn.execute(
            text(
                """
                SELECT class_label, cleaning_mode, engine_used, feature_count, inference_sec, cleaning_sec
                FROM extraction_cache_log
                WHERE aoi_id = :aoi
                ORDER BY created_at DESC;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

        comparisons = conn.execute(
            text(
                """
                SELECT a.aoi_id, a.name,
                       ROUND((GREATEST(ST_Area(a.bbox_utm), 1.0) / 1000000.0)::numeric, 3) AS area_sqkm,
                       (SELECT COUNT(*) FROM vlm_extracted_features v WHERE v.aoi_id = a.aoi_id) AS vlm_count,
                       (SELECT ROUND(COALESCE(AVG(v.confidence), 0)::numeric, 3) FROM vlm_extracted_features v WHERE v.aoi_id = a.aoi_id) AS avg_conf,
                       (SELECT COUNT(*) FROM osm_buildings b WHERE b.aoi_id = a.aoi_id) AS osm_bldg_count
                FROM aois a
                ORDER BY a.aoi_id;
                """
            )
        ).fetchall()

    # Spatial association rules for top class
    top_class = by_class[0].class_label if by_class else "storage tank"
    rules = SpatialAssociationRuleMiner().mine_rules(
        aoi_id=aoi_id,
        target_label=top_class,
        reference_layers=["osm_waterways", "osm_roads"],
        distance_meters=500.0,
    )

    with admin_eng.connect() as conn:
        job_stats = conn.execute(
            text(
                """
                SELECT status, COUNT(*) AS cnt
                FROM jobs WHERE aoi_id = :aoi GROUP BY status;
                """
            ),
            {"aoi": aoi_id},
        ).fetchall()

    total_vlm = sum(int(r.feature_count) for r in by_class)
    area_sqkm = float(aoi.area_sqkm)

    return {
        "aoi": {
            "aoi_id": aoi.aoi_id,
            "name": aoi.name,
            "utm_epsg": int(aoi.utm_epsg),
            "area_sqkm": round(area_sqkm, 4),
            "density_per_sqkm": round(total_vlm / area_sqkm, 2),
            "total_vlm_features": total_vlm,
        },
        "by_category": [
            {
                "class_label": r.class_label,
                "cleaning_mode": r.cleaning_mode,
                "feature_count": int(r.feature_count),
                "total_area_sqm": float(r.total_area_sqm or 0),
                "mean_area_sqm": float(r.mean_area_sqm or 0),
                "min_area_sqm": float(r.min_area_sqm or 0),
                "max_area_sqm": float(r.max_area_sqm or 0),
                "mean_confidence": float(r.mean_confidence or 0),
            }
            for r in by_class
        ],
        "confidence_histogram": [
            {"bucket": "0-25%", "count": int(conf_bins.b_0_25 or 0)},
            {"bucket": "25-50%", "count": int(conf_bins.b_25_50 or 0)},
            {"bucket": "50-75%", "count": int(conf_bins.b_50_75 or 0)},
            {"bucket": "75-100%", "count": int(conf_bins.b_75_100 or 0)},
        ],
        "waterway_distance_histogram": [
            {"bucket": "0-100m", "count": int(dist_bins.d_0_100 or 0)},
            {"bucket": "100-300m", "count": int(dist_bins.d_100_300 or 0)},
            {"bucket": "300-500m", "count": int(dist_bins.d_300_500 or 0)},
            {"bucket": ">500m", "count": int(dist_bins.d_gt_500 or 0)},
        ],
        "scatter_features": [
            {
                "id": int(s.id),
                "class_label": s.class_label,
                "area_sqm": float(s.area_sqm),
                "confidence": float(s.confidence),
                "lon": float(s.lon) if s.lon is not None else None,
                "lat": float(s.lat) if s.lat is not None else None,
            }
            for s in scatter_pts
        ],
        "association_rules": [r.model_dump() for r in rules],
        "cache_telemetry": [
            {
                "class_label": c.class_label,
                "cleaning_mode": c.cleaning_mode,
                "engine_used": c.engine_used,
                "feature_count": int(c.feature_count),
                "inference_sec": float(c.inference_sec),
                "cleaning_sec": float(c.cleaning_sec),
            }
            for c in cache_metrics
        ],
        "job_counts": {r.status: int(r.cnt) for r in job_stats},
        "gpu_telemetry": get_gpu_lock_status(),
        "aoi_comparisons": [
            {
                "aoi_id": c.aoi_id,
                "name": c.name,
                "area_sqkm": float(c.area_sqkm),
                "vlm_count": int(c.vlm_count),
                "density_per_sqkm": round(int(c.vlm_count) / max(float(c.area_sqkm), 0.0001), 2),
                "avg_confidence": float(c.avg_conf),
                "osm_buildings": int(c.osm_bldg_count),
            }
            for c in comparisons
            if c.aoi_id in accessible
        ],
    }
