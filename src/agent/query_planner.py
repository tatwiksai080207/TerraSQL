from __future__ import annotations
from typing import Optional, List, Tuple
from sqlalchemy import text

from db.connection import get_readonly_engine
from src.agent.llm_client import LLMClient
from src.agent.schemas import QueryPlan
from src.vision.cache_utils import (
    DEFAULT_MODEL_SIGNATURE,
    compute_extraction_cache_hash,
    normalize_class_label,
)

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

    def plan(
        self,
        user_query: str,
        aoi_id: str,
        cleaning_mode: str = "python_morph",
        extraction_mode: str = "terrasql_hybrid",
        imagery_id: str = "",
        model_signature: str = DEFAULT_MODEL_SIGNATURE,
        box_threshold: float = 0.12,
        text_threshold: float = 0.12,
        min_score: float = 0.22,
    ) -> QueryPlan:
        """Decompose user query and check config-aware cache (including zero-detection runs)."""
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

        requires_vlm, zero_targets, cache_hit = self._check_vlm_needed(
            aoi_id=plan.aoi_id,
            unmapped_targets=plan.unmapped_vlm_targets,
            cleaning_mode=cleaning_mode,
            extraction_mode=extraction_mode,
            imagery_id=imagery_id,
            model_signature=model_signature,
            box_threshold=box_threshold,
            text_threshold=text_threshold,
            min_score=min_score,
        )
        plan.requires_vlm = requires_vlm
        plan.zero_detection_targets = zero_targets
        plan.cache_hit = cache_hit
        return plan

    def _check_vlm_needed(
        self,
        aoi_id: str,
        unmapped_targets: List[str],
        cleaning_mode: str = "python_morph",
        extraction_mode: str = "terrasql_hybrid",
        imagery_id: str = "",
        model_signature: str = DEFAULT_MODEL_SIGNATURE,
        box_threshold: float = 0.12,
        text_threshold: float = 0.12,
        min_score: float = 0.22,
    ) -> Tuple[bool, List[str], bool]:
        """Verify cache hits by exact normalized class label, cleaning mode, and config hash (including 0-feature runs)."""
        if not unmapped_targets:
            return False, [], True

        zero_targets: List[str] = []
        any_missing = False

        with self.engine.connect() as conn:
            effective_imagery_id = imagery_id
            if not effective_imagery_id:
                effective_imagery_id = (
                    conn.execute(
                        text("SELECT COALESCE(imagery_id, '') FROM aois WHERE aoi_id = :aoi_id;"),
                        {"aoi_id": aoi_id},
                    ).scalar()
                    or ""
                )

            for raw_target in unmapped_targets:
                norm = normalize_class_label(raw_target) or raw_target.strip().lower()
                expected_hash = compute_extraction_cache_hash(
                    aoi_id=aoi_id,
                    class_label=norm,
                    extraction_mode=extraction_mode,
                    cleaning_mode=cleaning_mode,
                    imagery_id=effective_imagery_id,
                    model_signature=model_signature,
                    box_threshold=box_threshold,
                    text_threshold=text_threshold,
                    min_score=min_score,
                )

                cache_row = conn.execute(
                    text("""
                        SELECT feature_count, cache_hash
                        FROM extraction_cache_log
                        WHERE aoi_id = :aoi_id
                          AND LOWER(class_label) = :label
                          AND cleaning_mode = :cleaning_mode
                          AND extraction_mode = :extraction_mode
                        ORDER BY created_at DESC
                        LIMIT 1;
                    """),
                    {
                        "aoi_id": aoi_id,
                        "label": norm,
                        "cleaning_mode": cleaning_mode,
                        "extraction_mode": extraction_mode,
                    },
                ).fetchone()

                if cache_row is not None:
                    if cache_row.cache_hash and cache_row.cache_hash != expected_hash:
                        # Config, thresholds, model, or imagery changed -> invalidate cache cleanly
                        any_missing = True
                        continue
                    if int(cache_row.feature_count or 0) == 0:
                        zero_targets.append(norm)
                    # Both feature_count > 0 and feature_count == 0 with matching hash are cache hits!
                    continue

                # Legacy check only when extraction_cache_log has no entry at all AND default config matches
                if (
                    not imagery_id
                    and model_signature == DEFAULT_MODEL_SIGNATURE
                    and abs(box_threshold - 0.12) < 1e-6
                    and abs(text_threshold - 0.12) < 1e-6
                    and abs(min_score - 0.22) < 1e-6
                ):
                    row_cnt = conn.execute(
                        text("""
                            SELECT count(*)
                            FROM vlm_extracted_features
                            WHERE aoi_id = :aoi_id
                              AND LOWER(class_label) = :label
                              AND cleaning_mode = :cleaning_mode;
                        """),
                        {"aoi_id": aoi_id, "label": norm, "cleaning_mode": cleaning_mode},
                    ).scalar()
                    if row_cnt and int(row_cnt) > 0:
                        continue

                any_missing = True

        return any_missing, zero_targets, (not any_missing)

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
