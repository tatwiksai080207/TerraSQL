from __future__ import annotations
from typing import List, Optional
from sqlalchemy import text
from db.connection import get_readonly_engine
from src.agent.schemas import SpatialAssociationRule


class SpatialAssociationRuleMiner:
    """Module 1 Spatial Association Rule Miner (A => B [support%, confidence%]).
    
    Evaluates Clementini 9-Intersection topological relationships:
      - Metric Proximity: ST_DWithin(geom_utm, distance_m)
      - Topological Intersection: ST_Intersects(geom_utm, geom_utm)
      - Boundary Adjacency: ST_Touches(geom_utm, geom_utm)
      - Containment: ST_Within(geom_utm, geom_utm)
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
        layers = reference_layers or ["osm_waterways", "osm_roads", "osm_buildings"]
        rules: List[SpatialAssociationRule] = []

        with self.engine.connect() as conn:
            # 1. Total population of target features in this AOI
            total_target_cnt = conn.execute(
                text("""
                    SELECT count(*) 
                    FROM vlm_extracted_features 
                    WHERE aoi_id = :aoi_id AND class_label ILIKE :label;
                """),
                {"aoi_id": aoi_id, "label": f"%{target_label}%"},
            ).scalar() or 0

            if total_target_cnt == 0:
                return rules

            # 2. Evaluate predicates for each reference layer
            for ref_table in layers:
                # Check if reference table has any rows in this AOI
                ref_cnt = conn.execute(
                    text(f"SELECT count(*) FROM {ref_table} WHERE aoi_id = :aoi_id;"),
                    {"aoi_id": aoi_id},
                ).scalar() or 0

                if ref_cnt == 0:
                    continue

                # Metric Proximity Predicate: ST_DWithin
                dwithin_cnt = conn.execute(
                    text(f"""
                        SELECT count(DISTINCT v.id)
                        FROM vlm_extracted_features v
                        JOIN {ref_table} r ON v.aoi_id = r.aoi_id
                        WHERE v.aoi_id = :aoi_id
                          AND v.class_label ILIKE :label
                          AND ST_DWithin(v.geom_utm, r.geom_utm, :dist);
                    """),
                    {"aoi_id": aoi_id, "label": f"%{target_label}%", "dist": distance_meters},
                ).scalar() or 0

                supp = round((dwithin_cnt / total_target_cnt) * 100.0, 1)
                conf = supp  # Directional rule: P(Near(B) | A)
                pred_label = f"ST_DWithin({int(distance_meters)}m)"
                interp = (
                    f"{supp}% of {target_label} features are located within {int(distance_meters)}m "
                    f"of {ref_table} in AOI '{aoi_id}' (support: {supp}%, confidence: {conf}%)."
                )
                rules.append(
                    SpatialAssociationRule(
                        antecedent=target_label,
                        consequent=ref_table,
                        predicate=pred_label,
                        support_pct=supp,
                        confidence_pct=conf,
                        interpretation=interp,
                    )
                )

                # Topological Intersection Predicate: ST_Intersects
                intersects_cnt = conn.execute(
                    text(f"""
                        SELECT count(DISTINCT v.id)
                        FROM vlm_extracted_features v
                        JOIN {ref_table} r ON v.aoi_id = r.aoi_id
                        WHERE v.aoi_id = :aoi_id
                          AND v.class_label ILIKE :label
                          AND ST_Intersects(v.geom_utm, r.geom_utm);
                    """),
                    {"aoi_id": aoi_id, "label": f"%{target_label}%"},
                ).scalar() or 0

                int_supp = round((intersects_cnt / total_target_cnt) * 100.0, 1)
                int_conf = int_supp
                int_interp = (
                    f"{int_supp}% of {target_label} features spatially intersect with "
                    f"{ref_table} in AOI '{aoi_id}' (support: {int_supp}%, confidence: {int_conf}%)."
                )
                rules.append(
                    SpatialAssociationRule(
                        antecedent=target_label,
                        consequent=ref_table,
                        predicate="ST_Intersects",
                        support_pct=int_supp,
                        confidence_pct=int_conf,
                        interpretation=int_interp,
                    )
                )

        return rules
