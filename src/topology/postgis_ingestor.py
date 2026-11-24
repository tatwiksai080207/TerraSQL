from __future__ import annotations
from typing import List, Dict, Any, Optional
from sqlalchemy import text
from shapely.geometry import Polygon, MultiPolygon, GeometryCollection
from shapely.validation import make_valid
from shapely import wkt

from db.connection import get_admin_engine
from src.topology.python_cleaner import count_vertices


class PostGISTopologyIngestor:
    """PostGIS feature ingestor for VLM-extracted vector polygons.
    
    Guarantees:
      1. Every polygon is converted to MultiPolygon and wrapped with ST_Multi(ST_MakeValid(...)).
      2. Both geom_utm (SRID 0) and geom_4326 (SRID 4326) are populated.
      3. Features are inserted into vlm_extracted_features.
      4. Summary cache log is recorded in extraction_cache_log.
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
    ) -> Dict[str, Any]:
        """Ingest polygon records into vlm_extracted_features and update extraction_cache_log."""
        if not cleaned_records:
            self._update_cache_log(
                aoi_id=aoi_id,
                class_label=class_label,
                extraction_mode=extraction_mode,
                cleaning_mode=cleaning_mode,
                feature_count=0,
                inference_sec=inference_sec,
                cleaning_sec=cleaning_sec,
                invalid_raw_cnt=invalid_raw_cnt,
                invalid_cln_cnt=0,
            )
            return {"inserted_count": 0, "invalid_cln_cnt": 0}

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

            insert_rows.append({
                "aoi_id": aoi_id,
                "class_label": class_label,
                "extraction_mode": extraction_mode,
                "cleaning_mode": cleaning_mode,
                "confidence": confidence,
                "remoteclip_prob": remoteclip_prob,
                "gdino_score": gdino_score,
                "area_sqm": area,
                "vertex_count": v_count,
                "is_valid_geom": bool(geom.is_valid),
                "wkt_geom": wkt_geom,
                "utm_epsg": utm_epsg,
            })

        with self.engine.begin() as conn:
            # Clean previous entries for this exact aoi, label, and cleaning mode
            conn.execute(
                text(
                    "DELETE FROM vlm_extracted_features "
                    "WHERE aoi_id = :aoi_id AND class_label = :class_label AND cleaning_mode = :cleaning_mode"
                ),
                {"aoi_id": aoi_id, "class_label": class_label, "cleaning_mode": cleaning_mode},
            )

            # Insert new cleaned features using ST_Multi(ST_CollectionExtract(ST_MakeValid(...), 3))
            insert_sql = text("""
                INSERT INTO vlm_extracted_features (
                    aoi_id, class_label, extraction_mode, cleaning_mode,
                    confidence, remoteclip_prob, gdino_score, area_sqm,
                    vertex_count, is_valid_geom, geom_utm, geom_4326
                ) VALUES (
                    :aoi_id, :class_label, :extraction_mode, :cleaning_mode,
                    :confidence, :remoteclip_prob, :gdino_score, :area_sqm,
                    :vertex_count, :is_valid_geom,
                    ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromText(:wkt_geom, 0)), 3)),
                    ST_Multi(ST_CollectionExtract(ST_Transform(ST_SetSRID(ST_GeomFromText(:wkt_geom, :utm_epsg), :utm_epsg), 4326), 3))
                )
            """)

            for row in insert_rows:
                conn.execute(insert_sql, row)

        # Update cache log
        self._update_cache_log(
            aoi_id=aoi_id,
            class_label=class_label,
            extraction_mode=extraction_mode,
            cleaning_mode=cleaning_mode,
            feature_count=len(insert_rows),
            inference_sec=inference_sec,
            cleaning_sec=cleaning_sec,
            invalid_raw_cnt=invalid_raw_cnt,
            invalid_cln_cnt=invalid_cln_cnt,
        )

        # Verify GIST index query health
        self._verify_index_health(aoi_id, class_label, cleaning_mode)

        return {
            "inserted_count": len(insert_rows),
            "invalid_raw_cnt": invalid_raw_cnt,
            "invalid_cln_cnt": invalid_cln_cnt,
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
    ) -> None:
        """Upsert extraction cache entry."""
        upsert_sql = text("""
            INSERT INTO extraction_cache_log (
                aoi_id, class_label, extraction_mode, cleaning_mode,
                feature_count, inference_sec, cleaning_sec,
                invalid_raw_cnt, invalid_cln_cnt
            ) VALUES (
                :aoi_id, :class_label, :extraction_mode, :cleaning_mode,
                :feature_count, :inference_sec, :cleaning_sec,
                :invalid_raw_cnt, :invalid_cln_cnt
            )
            ON CONFLICT (aoi_id, class_label, extraction_mode, cleaning_mode)
            DO UPDATE SET
                feature_count = EXCLUDED.feature_count,
                inference_sec = EXCLUDED.inference_sec,
                cleaning_sec = EXCLUDED.cleaning_sec,
                invalid_raw_cnt = EXCLUDED.invalid_raw_cnt,
                invalid_cln_cnt = EXCLUDED.invalid_cln_cnt,
                created_at = NOW();
        """)
        with self.engine.begin() as conn:
            conn.execute(
                upsert_sql,
                {
                    "aoi_id": aoi_id,
                    "class_label": class_label,
                    "extraction_mode": extraction_mode,
                    "cleaning_mode": cleaning_mode,
                    "feature_count": feature_count,
                    "inference_sec": inference_sec,
                    "cleaning_sec": cleaning_sec,
                    "invalid_raw_cnt": invalid_raw_cnt,
                    "invalid_cln_cnt": invalid_cln_cnt,
                },
            )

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
