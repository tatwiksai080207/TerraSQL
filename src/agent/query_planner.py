from __future__ import annotations
from typing import Optional, List
from sqlalchemy import text

from db.connection import get_readonly_engine
from src.agent.llm_client import LLMClient
from src.agent.schemas import QueryPlan

PLANNER_SYSTEM_PROMPT = """You are the Neuro-Symbolic Query Planner for TerraSQL, an aerial GIS intelligence engine.
Your task is to decompose a natural language user query into a structured execution plan.

Available PostGIS tables:
1. 'osm_waterways': Mapped rivers, canals, streams, and lakes from OpenStreetMap.
2. 'osm_roads': Mapped highway and road networks from OpenStreetMap.
3. 'osm_buildings': Standard mapped building footprints from OpenStreetMap.
4. 'vlm_extracted_features': AI-extracted aerial features (e.g. storage tank, solar farm, warehouse, aircraft, oil well).

Guidelines:
- Identify if the user mentions waterways, rivers, canals -> add 'osm_waterways' to known_osm_layers.
- Identify if the user mentions roads, highways, streets -> add 'osm_roads' to known_osm_layers.
- Identify if the user mentions buildings -> add 'osm_buildings' to known_osm_layers.
- Identify aerial visual objects (such as 'storage tank', 'solar panel', 'shed', 'crane') that are unmapped in standard OSM -> add to unmapped_vlm_targets (lowercase singular).
- Identify spatial predicates (e.g. 'within 500 meters' -> 'ST_DWithin(500m)', 'intersecting' -> 'ST_Intersects').
- Set aoi_id to the provided target AOI.
"""


class QueryPlanner:
    """Neuro-symbolic query planner decomposing user questions and checking database feature cache."""

    def __init__(self, llm_client: Optional[LLMClient] = None, engine=None) -> None:
        self.llm = llm_client or LLMClient()
        self.engine = engine or get_readonly_engine()

    def plan(self, user_query: str, aoi_id: str) -> QueryPlan:
        """Decompose user query and determine whether VLM inference is required."""
        prompt = f"User Query: '{user_query}'\nTarget AOI: '{aoi_id}'"

        try:
            plan = self.llm.generate_structured(
                prompt=prompt,
                schema=QueryPlan,
                system_prompt=PLANNER_SYSTEM_PROMPT,
            )
            plan.raw_query = user_query
            plan.aoi_id = aoi_id
        except Exception as e:
            print(f"[QueryPlanner] LLM decomposition warning: {e}. Falling back to heuristic planner.")
            plan = self._heuristic_plan(user_query, aoi_id)

        # Check feature cache in PostGIS to determine if VLM inference is needed
        plan.requires_vlm = self._check_vlm_needed(plan.aoi_id, plan.unmapped_vlm_targets)
        return plan

    def _check_vlm_needed(self, aoi_id: str, unmapped_targets: List[str]) -> bool:
        """Check if any unmapped visual features are missing from PostGIS vlm_extracted_features."""
        if not unmapped_targets:
            return False

        with self.engine.connect() as conn:
            for target in unmapped_targets:
                # Check if features exist for this AOI and target label
                row_cnt = conn.execute(
                    text("""
                        SELECT count(*) 
                        FROM vlm_extracted_features
                        WHERE aoi_id = :aoi_id AND class_label ILIKE :label;
                    """),
                    {"aoi_id": aoi_id, "label": f"%{target.strip()}%"},
                ).scalar()
                if not row_cnt or row_cnt == 0:
                    return True
        return False

    @staticmethod
    def _heuristic_plan(user_query: str, aoi_id: str) -> QueryPlan:
        """Rule-based fallback planner if LLM endpoint is unreachable."""
        q = user_query.lower()
        known = []
        if any(w in q for w in ["water", "river", "canal", "lake", "stream"]):
            known.append("osm_waterways")
        if any(w in q for w in ["road", "highway", "street"]):
            known.append("osm_roads")
        if any(w in q for w in ["building", "shed"]):
            known.append("osm_buildings")

        unmapped = []
        if "tank" in q:
            unmapped.append("storage tank")
        elif "solar" in q:
            unmapped.append("solar farm")
        elif "aircraft" in q or "plane" in q:
            unmapped.append("aircraft")

        ops = []
        if "within" in q or "distance" in q or "near" in q:
            ops.append("ST_DWithin")
        if "intersect" in q or "touch" in q:
            ops.append("ST_Intersects")

        return QueryPlan(
            raw_query=user_query,
            aoi_id=aoi_id,
            known_osm_layers=known,
            unmapped_vlm_targets=unmapped,
            spatial_operations=ops,
            requires_vlm=False,
            reasoning="Heuristic fallback plan.",
        )
