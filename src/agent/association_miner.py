from __future__ import annotations
from typing import List, Optional, Set
from sqlalchemy import text
from db.connection import get_readonly_engine
from src.agent.schemas import SpatialAssociationRule
from src.vision.cache_utils import normalize_class_label

SUPPORTED_REFERENCE_LAYERS: Set[str] = {"osm_waterways", "osm_roads", "osm_buildings"}


class SpatialAssociationRuleMiner:
    """Module 1 Spatial Association Rule Miner (A => B [support%, confidence%, lift]).

    Evaluates Clementini 9-Intersection topological relationships:
      - Metric Proximity: ST_DWithin(geom_utm, distance_m)
      - Topological Intersection: ST_Intersects(geom_utm, geom_utm)
    Separates global AOI Support P(A and B) from conditional Confidence P(B | A) and Lift.
    """

    def __init__(self, engine=None) -> None:
        self.engine = engine or get_readonly_engine()

    def mine_rules(
        self,
        aoi_id: str,
        target_label: str = "storage tank",
        reference_layers: Optional[List[str]] = None,
        distance_meters: float = 500.0,
    ) -> List[SpatialAssociationRule]:
        """Mine spatial association rules relating target VLM features to OSM context layers."""
        layers = [
            lyr for lyr in (reference_layers or ["osm_waterways", "osm_roads", "osm_buildings"])
            if lyr in SUPPORTED_REFERENCE_LAYERS
        ]
        norm_label = normalize_class_label(target_label) or target_label.strip().lower()
        rules: List[SpatialAssociationRule] = []
        if not layers or not norm_label:
            return rules

        with self.engine.connect() as conn:
            # 1. Total population of exact normalized target features |A| in this AOI
            total_target_cnt = int(
                conn.execute(
                    text("""
                        SELECT count(*)
                        FROM vlm_extracted_features
                        WHERE aoi_id = :aoi_id AND LOWER(class_label) = :label;
                    """),
                    {"aoi_id": aoi_id, "label": norm_label},
                ).scalar()
                or 0
            )

            if total_target_cnt == 0:
                return rules

            # 2. Compute total AOI entity universe N across extracted + reference context tables
            universe_row = conn.execute(
                text("""
                    SELECT
                        (SELECT count(*) FROM vlm_extracted_features WHERE aoi_id = :aoi_id) +
                        (SELECT count(*) FROM osm_waterways WHERE aoi_id = :aoi_id) +
                        (SELECT count(*) FROM osm_roads WHERE aoi_id = :aoi_id) +
                        (SELECT count(*) FROM osm_buildings WHERE aoi_id = :aoi_id) AS total_entities
                """),
                {"aoi_id": aoi_id},
            ).scalar()
            universe_total = max(int(universe_row or 0), total_target_cnt)

            # 3. Evaluate predicates for each reference layer
            for ref_table in layers:
                ref_cnt = int(
                    conn.execute(
                        text(f"SELECT count(*) FROM {ref_table} WHERE aoi_id = :aoi_id;"),
                        {"aoi_id": aoi_id},
                    ).scalar()
                    or 0
                )

                if ref_cnt == 0:
                    continue

                effective_universe = max(universe_total, total_target_cnt + ref_cnt)
                p_b = max(ref_cnt / effective_universe, 1e-6)

                # Metric Proximity Predicate: ST_DWithin
                dwithin_cnt = int(
                    conn.execute(
                        text(f"""
                            SELECT count(DISTINCT v.id)
                            FROM vlm_extracted_features v
                            JOIN {ref_table} r ON v.aoi_id = r.aoi_id
                            WHERE v.aoi_id = :aoi_id
                              AND LOWER(v.class_label) = :label
                              AND ST_DWithin(v.geom_utm, r.geom_utm, :dist);
                        """),
                        {"aoi_id": aoi_id, "label": norm_label, "dist": float(distance_meters)},
                    ).scalar()
                    or 0
                )

                supp = round((dwithin_cnt / effective_universe) * 100.0, 2)
                conf = round((dwithin_cnt / total_target_cnt) * 100.0, 2)
                lift = round((dwithin_cnt / total_target_cnt) / p_b, 3)
                pred_label = f"ST_DWithin({int(round(distance_meters))}m)"
                interp = (
                    f"{conf:.1f}% of '{norm_label}' features ({dwithin_cnt}/{total_target_cnt}) lie within "
                    f"{int(round(distance_meters))}m of {ref_table} in AOI '{aoi_id}' "
                    f"(support across {effective_universe} AOI entities: {supp:.2f}%, confidence: {conf:.2f}%, lift: {lift:.2f})."
                )
                rules.append(
                    SpatialAssociationRule(
                        antecedent=target_label,
                        consequent=ref_table,
                        predicate=pred_label,
                        antecedent_count=total_target_cnt,
                        consequent_count=ref_cnt,
                        matched_count=dwithin_cnt,
                        universe_count=effective_universe,
                        support_pct=supp,
                        confidence_pct=conf,
                        lift=lift,
                        interpretation=interp,
                    )
                )

                # Topological Intersection Predicate: ST_Intersects
                intersects_cnt = int(
                    conn.execute(
                        text(f"""
                            SELECT count(DISTINCT v.id)
                            FROM vlm_extracted_features v
                            JOIN {ref_table} r ON v.aoi_id = r.aoi_id
                            WHERE v.aoi_id = :aoi_id
                              AND LOWER(v.class_label) = :label
                              AND ST_Intersects(v.geom_utm, r.geom_utm);
                        """),
                        {"aoi_id": aoi_id, "label": norm_label},
                    ).scalar()
                    or 0
                )

                int_supp = round((intersects_cnt / effective_universe) * 100.0, 2)
                int_conf = round((intersects_cnt / total_target_cnt) * 100.0, 2)
                int_lift = round((intersects_cnt / total_target_cnt) / p_b, 3)
                int_interp = (
                    f"{int_conf:.1f}% of '{norm_label}' features ({intersects_cnt}/{total_target_cnt}) overlap "
                    f"{ref_table} in AOI '{aoi_id}' "
                    f"(support: {int_supp:.2f}%, confidence: {int_conf:.2f}%, lift: {int_lift:.2f})."
                )
                rules.append(
                    SpatialAssociationRule(
                        antecedent=target_label,
                        consequent=ref_table,
                        predicate="ST_Intersects",
                        antecedent_count=total_target_cnt,
                        consequent_count=ref_cnt,
                        matched_count=intersects_cnt,
                        universe_count=effective_universe,
                        support_pct=int_supp,
                        confidence_pct=int_conf,
                        lift=int_lift,
                        interpretation=int_interp,
                    )
                )

        return rules
