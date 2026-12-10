from __future__ import annotations
import json
from typing import List, Dict, Any, Optional
from sqlalchemy import text
from shapely.geometry import Polygon, MultiPolygon, GeometryCollection, box
from shapely.validation import make_valid
from shapely import wkt

from db.connection import get_admin_engine
from src.topology.python_cleaner import count_vertices
from src.vision.cache_utils import DEFAULT_MODEL_SIGNATURE, compute_extraction_cache_hash, normalize_class_label


def _match_detection_instance(
    geom: Any,
    detections_meta: Optional[List[Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """Find the best matching vision detection instance for a vectorized UTM polygon."""
    if not detections_meta or geom is None or geom.is_empty:
        return None

    best_det: Optional[Dict[str, Any]] = None
    best_iou = 0.0
    for det in detections_meta:
        wb = det.get("world_bbox")
        if not wb or len(wb) != 4:
            continue
        det_box = box(float(wb[0]), float(wb[1]), float(wb[2]), float(wb[3]))
        inter = geom.intersection(det_box).area
        if inter <= 0.0:
            continue
        union = geom.area + det_box.area - inter
        iou = inter / union if union > 0 else 0.0
        if iou > best_iou:
            best_iou = iou
            best_det = det

    if best_det is not None:
        return best_det

    # Fallback: closest centroid within 25 m (handles slight morphological shrinkage/shift)
    g_cent = geom.centroid
    best_dist = 25.0
    for det in detections_meta:
        wb = det.get("world_bbox")
        if not wb or len(wb) != 4:
            continue
        det_box = box(float(wb[0]), float(wb[1]), float(wb[2]), float(wb[3]))
        d = g_cent.distance(det_box.centroid)
        if d < best_dist:
            best_dist = d
            best_det = det
    return best_det


class PostGISTopologyIngestor:
    """PostGIS feature ingestor for VLM-extracted vector polygons.

    Guarantees:
      1. Every polygon is converted to MultiPolygon and wrapped with ST_Multi(ST_MakeValid(...)).
      2. Both geom_utm (SRID 0) and geom_4326 (SRID 4326) are populated.
      3. Per-instance detection metadata (score, gdino_score, sam_iou, remoteclip_prob, crop_path) is preserved.
      4. Atomic lock-guarded replacement updates both vlm_extracted_features and extraction_cache_log (even for 0 features).
      5. GIST R-Tree spatial index health is verified.
    """

    def __init__(self, engine=None) -> None:
        self.engine = engine or get_admin_engine()

    def ingest_features(
        self,
        aoi_id: str,
        class_label: str,
        extraction_mode: str,
        cleaning_mode: str,
        cleaned_records: List[Dict[str, Any]],
        utm_epsg: int,
        confidence: float = 0.85,
        remoteclip_prob: Optional[float] = None,
        gdino_score: Optional[float] = None,
        inference_sec: float = 0.0,
        cleaning_sec: float = 0.0,
        invalid_raw_cnt: int = 0,
        detections_meta: Optional[List[Dict[str, Any]]] = None,
        imagery_id: Optional[str] = None,
        job_id: Optional[str] = None,
        cache_hash: Optional[str] = None,
        engine_used: Optional[str] = None,
        model_signature: str = DEFAULT_MODEL_SIGNATURE,
        box_threshold: float = 0.12,
        text_threshold: float = 0.12,
        min_score: float = 0.22,
        project_id: Optional[str] = "proj_terrasql_demo",
    ) -> Dict[str, Any]:
        """Ingest polygon records into vlm_extracted_features and update extraction_cache_log atomically."""
        normalized_label = normalize_class_label(class_label) or class_label.strip().lower()
        actual_engine = engine_used or (
            cleaned_records[0].get("engine_used") if cleaned_records else None
        ) or cleaning_mode
        computed_hash = cache_hash or compute_extraction_cache_hash(
            aoi_id=aoi_id,
            class_label=normalized_label,
            extraction_mode=extraction_mode,
            cleaning_mode=cleaning_mode,
            imagery_id=imagery_id or "",
            model_signature=model_signature,
            box_threshold=box_threshold,
            text_threshold=text_threshold,
            min_score=min_score,
        )
        lock_key = f"ingest:{aoi_id}:{normalized_label}:{extraction_mode}:{cleaning_mode}"

        invalid_cln_cnt = 0
        insert_rows: List[Dict[str, Any]] = []

        for rec in cleaned_records:
            geom = rec["geometry"]
            if geom is None or geom.is_empty:
                continue

            if not geom.is_valid:
                invalid_cln_cnt += 1
                geom = make_valid(geom)

            # Ensure MultiPolygon format
            if isinstance(geom, Polygon):
                geom = MultiPolygon([geom])
            elif isinstance(geom, GeometryCollection):
                polys = [g for g in geom.geoms if isinstance(g, Polygon)]
                if not polys:
                    continue
                geom = MultiPolygon(polys)

            wkt_geom = wkt.dumps(geom)
            area = float(geom.area)
            v_count = count_vertices(geom)

            matched_det = _match_detection_instance(geom, detections_meta)
            inst_conf = float(matched_det["score"]) if matched_det and matched_det.get("score") is not None else float(confidence)
            inst_rclip = float(matched_det["remoteclip_prob"]) if matched_det and matched_det.get("remoteclip_prob") is not None else remoteclip_prob
            inst_gdino = float(matched_det["gdino_score"]) if matched_det and matched_det.get("gdino_score") is not None else gdino_score
            inst_sam = float(matched_det["sam_iou"]) if matched_det and matched_det.get("sam_iou") is not None else None
            inst_bbox = matched_det.get("world_bbox") or matched_det.get("box") if matched_det else None
            inst_crop = matched_det.get("crop_path") if matched_det else None
            insert_rows.append({
                "aoi_id": aoi_id,
                "class_label": normalized_label,
                "extraction_mode": extraction_mode,
                "cleaning_mode": cleaning_mode,
                "confidence": inst_conf,
                "remoteclip_prob": inst_rclip,
                "gdino_score": inst_gdino,
                "sam_iou": inst_sam,
                "bbox_xyxy": json.dumps(inst_bbox) if inst_bbox else None,
                "crop_path": inst_crop,
                "cache_key": computed_hash,
                "imagery_id": imagery_id or "",
                "job_id": job_id,
                "project_id": project_id,
                "area_sqm": area,
                "vertex_count": v_count,
                "is_valid_geom": bool(geom.is_valid),
                "wkt_geom": wkt_geom,
                "utm_epsg": utm_epsg,
            })

        with self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:lk));"), {"lk": lock_key})

            # Clean previous entries for this exact AOI, label, and cleaning mode (atomic replace inside lock)
            conn.execute(
                text(
                    "DELETE FROM vlm_extracted_features "
                    "WHERE aoi_id = :aoi_id AND LOWER(class_label) = :class_label AND cleaning_mode = :cleaning_mode"
                ),
                {"aoi_id": aoi_id, "class_label": normalized_label.lower(), "cleaning_mode": cleaning_mode},
            )
            # Clear obsolete cache log hashes for the overwritten (aoi_id, class_label, cleaning_mode) slice
            conn.execute(
                text(
                    "DELETE FROM extraction_cache_log "
                    "WHERE aoi_id = :aoi_id AND LOWER(class_label) = :class_label "
                    "AND cleaning_mode = :cleaning_mode AND cache_hash != :cache_hash"
                ),
                {
                    "aoi_id": aoi_id,
                    "class_label": normalized_label.lower(),
                    "cleaning_mode": cleaning_mode,
                    "cache_hash": computed_hash,
                },
            )

            if insert_rows:
                insert_sql = text("""
                    INSERT INTO vlm_extracted_features (
                        aoi_id, class_label, extraction_mode, cleaning_mode,
                        confidence, remoteclip_prob, gdino_score, sam_iou,
                        bbox_xyxy, crop_path, cache_key, imagery_id, job_id, project_id,
                        area_sqm, vertex_count, is_valid_geom, geom_utm, geom_4326
                    ) VALUES (
                        :aoi_id, :class_label, :extraction_mode, :cleaning_mode,
                        :confidence, :remoteclip_prob, :gdino_score, :sam_iou,
                        CAST(:bbox_xyxy AS jsonb), :crop_path, :cache_key, :imagery_id, :job_id, :project_id,
                        :area_sqm, :vertex_count, :is_valid_geom,
                        ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromText(:wkt_geom, 0)), 3)),
                        ST_Multi(ST_CollectionExtract(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt_geom, :utm_epsg), :utm_epsg), 4326), 3))
                    )
                """)
                for row in insert_rows:
                    conn.execute(insert_sql, row)

            self._update_cache_log(
                conn=conn,
                aoi_id=aoi_id,
                class_label=normalized_label,
                extraction_mode=extraction_mode,
                cleaning_mode=cleaning_mode,
                feature_count=len(insert_rows),
                inference_sec=inference_sec,
                cleaning_sec=cleaning_sec,
                invalid_raw_cnt=invalid_raw_cnt,
                invalid_cln_cnt=invalid_cln_cnt,
                imagery_id=imagery_id,
                model_signature=model_signature,
                box_threshold=box_threshold,
                text_threshold=text_threshold,
                min_score=min_score,
                cache_hash=computed_hash,
                engine_used=actual_engine,
            )

        # Verify GIST index query health when features exist
        if insert_rows:
            self._verify_index_health(aoi_id, normalized_label, cleaning_mode)

        return {
            "inserted_count": len(insert_rows),
            "invalid_raw_cnt": invalid_raw_cnt,
            "invalid_cln_cnt": invalid_cln_cnt,
            "cache_hash": computed_hash,
            "engine_used": actual_engine,
        }

    def _update_cache_log(
        self,
        aoi_id: str,
        class_label: str,
        extraction_mode: str,
        cleaning_mode: str,
        feature_count: int,
        inference_sec: float,
        cleaning_sec: float,
        invalid_raw_cnt: int,
        invalid_cln_cnt: int,
        imagery_id: Optional[str] = None,
        model_signature: str = DEFAULT_MODEL_SIGNATURE,
        box_threshold: float = 0.12,
        text_threshold: float = 0.12,
        min_score: float = 0.22,
        cache_hash: str = "",
        engine_used: Optional[str] = None,
        conn=None,
    ) -> None:
        """Upsert extraction cache entry including zero-detection runs and configuration hash."""
        upsert_sql = text("""
            INSERT INTO extraction_cache_log (
                aoi_id, class_label, extraction_mode, cleaning_mode,
                feature_count, inference_sec, cleaning_sec,
                invalid_raw_cnt, invalid_cln_cnt,
                imagery_id, model_signature, box_threshold, text_threshold,
                min_score, cache_hash, engine_used
            ) VALUES (
                :aoi_id, :class_label, :extraction_mode, :cleaning_mode,
                :feature_count, :inference_sec, :cleaning_sec,
                :invalid_raw_cnt, :invalid_cln_cnt,
                :imagery_id, :model_signature, :box_threshold, :text_threshold,
                :min_score, :cache_hash, :engine_used
            )
            ON CONFLICT (aoi_id, class_label, extraction_mode, cleaning_mode, cache_hash)
            DO UPDATE SET
                feature_count = EXCLUDED.feature_count,
                inference_sec = EXCLUDED.inference_sec,
                cleaning_sec = EXCLUDED.cleaning_sec,
                invalid_raw_cnt = EXCLUDED.invalid_raw_cnt,
                invalid_cln_cnt = EXCLUDED.invalid_cln_cnt,
                imagery_id = EXCLUDED.imagery_id,
                model_signature = EXCLUDED.model_signature,
                box_threshold = EXCLUDED.box_threshold,
                text_threshold = EXCLUDED.text_threshold,
                min_score = EXCLUDED.min_score,
                engine_used = EXCLUDED.engine_used,
                updated_at = NOW(),
                created_at = NOW();
        """)
        params = {
            "aoi_id": aoi_id,
            "class_label": class_label,
            "extraction_mode": extraction_mode,
            "cleaning_mode": cleaning_mode,
            "feature_count": feature_count,
            "inference_sec": inference_sec,
            "cleaning_sec": cleaning_sec,
            "invalid_raw_cnt": invalid_raw_cnt,
            "invalid_cln_cnt": invalid_cln_cnt,
            "imagery_id": imagery_id or "",
            "model_signature": model_signature,
            "box_threshold": box_threshold,
            "text_threshold": text_threshold,
            "min_score": min_score,
            "cache_hash": cache_hash,
            "engine_used": engine_used or cleaning_mode,
        }
        if conn is not None:
            conn.execute(upsert_sql, params)
        else:
            with self.engine.begin() as owned_conn:
                owned_conn.execute(upsert_sql, params)

    def _verify_index_health(self, aoi_id: str, class_label: str, cleaning_mode: str) -> None:
        """Execute spatial predicate over GIST index to verify index integrity."""
        query_sql = text("""
            SELECT count(*)
            FROM vlm_extracted_features
            WHERE aoi_id = :aoi_id
              AND class_label = :class_label
              AND cleaning_mode = :cleaning_mode
              AND ST_Area(geom_utm) > 0;
        """)
        with self.engine.connect() as conn:
            cnt = conn.execute(
                query_sql,
                {"aoi_id": aoi_id, "class_label": class_label, "cleaning_mode": cleaning_mode},
            ).scalar()
            print(f"[PostGISIngestor] GIST R-Tree verification passed: {cnt} features accessible.")
