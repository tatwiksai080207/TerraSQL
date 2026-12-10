from __future__ import annotations
import json
import re
import time
from pathlib import Path
from typing import Optional, Dict, Any, List, Set

from src.agent.schemas import QueryPlan, PipelineResponse
from src.agent.query_planner import QueryPlanner
from src.agent.sql_generator import SQLGenerator
from src.agent.association_miner import SpatialAssociationRuleMiner
from src.ingestion.crs_utils import get_utm_epsg
from src.topology.postgis_ingestor import PostGISTopologyIngestor
from src.topology.python_cleaner import PythonTopologyCleaner
from src.topology.grass_cleaner import GrassTopologyCleaner
from src.vision.cache_utils import DEFAULT_MODEL_SIGNATURE, compute_extraction_cache_hash, normalize_class_label
from src.workers.locks import acquire_gpu_lock


def _extract_distance_meters(user_query: str, spatial_ops: List[str], default_m: float = 500.0) -> float:
    """Parse spatial proximity threshold in meters from query text or query plan operations."""
    combined = " ".join([user_query] + (spatial_ops or []))
    km_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:km|kilometers?|kilometres?)\b", combined, re.IGNORECASE)
    if km_match:
        return max(float(km_match.group(1)) * 1000.0, 1.0)
    m_match = re.search(
        r"(?:st_dwithin\s*\(|within|under|less than|<|near(?:by)?|buffer(?:\s+of)?)\s*(\d+(?:\.\d+)?)\s*(?:m|meters?|metres?)?\b",
        combined,
        re.IGNORECASE,
    )
    if m_match:
        return max(float(m_match.group(1)), 1.0)
    unit_match = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:m|meters?|metres?)\b", combined, re.IGNORECASE)
    if unit_match:
        return max(float(unit_match.group(1)), 1.0)
    return default_m


class GeoAgentOrchestrator:
    """Closed-loop orchestrator coordinating neuro-symbolic planning, VLM extraction, SQLGuard, and rule mining."""

    def __init__(
        self,
        planner: Optional[QueryPlanner] = None,
        sql_gen: Optional[SQLGenerator] = None,
        miner: Optional[SpatialAssociationRuleMiner] = None,
        ingestor: Optional[PostGISTopologyIngestor] = None,
    ) -> None:
        self.planner = planner or QueryPlanner()
        self.sql_gen = sql_gen or SQLGenerator()
        self.miner = miner or SpatialAssociationRuleMiner()
        self.ingestor = ingestor or PostGISTopologyIngestor()

    def execute(
        self,
        user_query: str,
        aoi_id: str,
        cleaning_mode: str = "python_morph",
        allowed_aoi_ids: Optional[Set[str]] = None,
        imagery_id: str = "",
        box_threshold: float = 0.12,
        text_threshold: float = 0.12,
        min_score: float = 0.22,
        allow_extraction: bool = True,
    ) -> PipelineResponse:
        """Execute end-to-end user query pipeline."""
        start_time = time.perf_counter()
        warnings: List[str] = []

        # Step 1: Decompose query into QueryPlan & inspect config-hashed cache
        plan = self.planner.plan(
            user_query,
            aoi_id,
            cleaning_mode=cleaning_mode,
            imagery_id=imagery_id,
            box_threshold=box_threshold,
            text_threshold=text_threshold,
            min_score=min_score,
        )
        print(f"[Orchestrator] Decomposed query: OSM={plan.known_osm_layers}, VLM={plan.unmapped_vlm_targets}, VLM_needed={plan.requires_vlm}")

        if plan.zero_detection_targets:
            warnings.append(
                f"Cached extraction completed previously with 0 detections for: {', '.join(plan.zero_detection_targets)}."
            )

        # Step 2: On-demand VLM extraction if unmapped targets are missing or cache config changed
        if plan.requires_vlm and not allow_extraction:
            warnings.append("New detection requires editor access. The query uses existing data.")
        if plan.requires_vlm and allow_extraction:
            extraction_warnings = self._trigger_vlm_extraction(
                aoi_id=aoi_id,
                unmapped_targets=plan.unmapped_vlm_targets,
                cleaning_mode=cleaning_mode,
                imagery_id=imagery_id,
                box_threshold=box_threshold,
                text_threshold=text_threshold,
                min_score=min_score,
            )
            warnings.extend(extraction_warnings)

        # Step 3: Text-to-PostGIS SQL generation with SQLGuard and self-healing loop
        sql_resp = self.sql_gen.generate_and_execute(
            plan,
            allowed_aoi_ids=allowed_aoi_ids,
            required_aoi_id=aoi_id,
        )
        if sql_resp.guard_error:
            warnings.append(f"SQLGuard blocked query: {sql_resp.guard_error}")
        if sql_resp.execution_error:
            warnings.append(f"SQL execution failed: {sql_resp.execution_error}")

        # Step 4: Build GeoJSON FeatureCollection AND preserve tabular/scalar rows
        features: List[Dict[str, Any]] = []
        tabular_rows: List[Dict[str, Any]] = []
        tabular_cols: List[str] = []

        for row in sql_resp.rows:
            geom_dict = None
            props: Dict[str, Any] = {}
            for k, v in row.items():
                if "geojson" in k.lower() and isinstance(v, str) and not geom_dict:
                    try:
                        parsed = json.loads(v)
                        if isinstance(parsed, dict) and "type" in parsed and "coordinates" in parsed:
                            geom_dict = parsed
                    except Exception:
                        props[k] = v
                elif k not in ("geom_utm", "geom_4326"):
                    props[k] = v

            if not tabular_cols and props:
                tabular_cols = list(props.keys())
            if props:
                tabular_rows.append(props)

            if geom_dict:
                features.append({
                    "type": "Feature",
                    "geometry": geom_dict,
                    "properties": props,
                })

        geojson_payload = {
            "type": "FeatureCollection",
            "features": features,
        }

        scalar_result = None
        if len(tabular_rows) == 1 and len(tabular_cols) == 1 and not features:
            scalar_result = tabular_rows[0][tabular_cols[0]]

        # Step 5: Mine Module 1 Spatial Association Rules using query-extracted distance
        assoc_dist_m = _extract_distance_meters(user_query, plan.spatial_operations, default_m=500.0)
        target_label = plan.unmapped_vlm_targets[0] if plan.unmapped_vlm_targets else "feature"
        rules = self.miner.mine_rules(
            aoi_id=aoi_id,
            target_label=target_label,
            reference_layers=plan.known_osm_layers or ["osm_waterways", "osm_roads"],
            distance_meters=assoc_dist_m,
        )

        elapsed_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

        return PipelineResponse(
            query=user_query,
            aoi_id=aoi_id,
            plan=plan,
            sql=sql_resp.sql,
            row_count=sql_resp.row_count,
            columns=tabular_cols or sql_resp.columns,
            rows=tabular_rows or sql_resp.rows,
            scalar_result=scalar_result,
            warnings=warnings,
            guard_error=sql_resp.guard_error,
            execution_error=sql_resp.execution_error,
            execution_time_ms=elapsed_ms,
            total_latency_ms=elapsed_ms,
            llm_latency_ms=sql_resp.llm_latency_ms,
            postgis_latency_ms=sql_resp.postgis_latency_ms,
            explain_analyze=sql_resp.explain_analyze,
            geojson=geojson_payload,
            association_rules=rules,
        )

    def _trigger_vlm_extraction(
        self,
        aoi_id: str,
        unmapped_targets: List[str],
        cleaning_mode: str,
        imagery_id: str = "",
        box_threshold: float = 0.12,
        text_threshold: float = 0.12,
        min_score: float = 0.22,
    ) -> List[str]:
        """Trigger lock-guarded tiled vision extraction and PostGIS ingestion."""
        warnings: List[str] = []
        from sqlalchemy import text
        import rasterio
        from rasterio.warp import transform_bounds
        from src.vision.tiled_inference import TiledInferenceEngine

        raster_path: Optional[Path] = None
        utm_epsg: Optional[int] = None
        project_id = "proj_terrasql_demo"
        active_imagery_id = imagery_id

        with self.planner.engine.connect() as conn:
            row = conn.execute(
                text("SELECT raster_path, utm_epsg, project_id, imagery_id FROM aois WHERE aoi_id = :aoi_id"),
                {"aoi_id": aoi_id},
            ).fetchone()
            if row:
                if row.raster_path and Path(row.raster_path).exists():
                    raster_path = Path(row.raster_path)
                utm_epsg = row.utm_epsg
                project_id = row.project_id or project_id
                active_imagery_id = active_imagery_id or (row.imagery_id or "")

        if not raster_path:
            for p in (Path(f"data/aois/{aoi_id}.tif"), Path(f"data/aois/{aoi_id}/{aoi_id}.tif")):
                if p.exists():
                    raster_path = p
                    break

        if not raster_path:
            msg = f"GeoTIFF raster for AOI '{aoi_id}' not found on disk; skipped VLM extraction."
            print(f"[Orchestrator] Warning: {msg}")
            warnings.append(msg)
            return warnings

        # Dynamically compute UTM EPSG from GeoTIFF bounds if absent from AOI record (never hardcode 32615)
        if not utm_epsg:
            with rasterio.open(raster_path) as src:
                crs_epsg = src.crs.to_epsg() if src.crs else None
                if crs_epsg and (32601 <= crs_epsg <= 32660 or 32701 <= crs_epsg <= 32760):
                    utm_epsg = int(crs_epsg)
                elif src.crs:
                    w, s, e, n = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
                    utm_epsg = get_utm_epsg((w + e) / 2.0, (s + n) / 2.0)

        if not utm_epsg:
            warnings.append(f"Could not determine valid UTM CRS for AOI '{aoi_id}'.")
            return warnings

        out_dir = Path("outputs") / aoi_id
        engine = TiledInferenceEngine()

        with acquire_gpu_lock(holder_id=f"orchestrator:{aoi_id}"):
            for raw_target in unmapped_targets:
                target = normalize_class_label(raw_target) or raw_target.strip().lower()
                print(f"[Orchestrator] Running VLM extraction for '{target}' on {raster_path} (EPSG:{utm_epsg})...")
                res = engine.run_on_geotiff(
                    geotiff_path=raster_path,
                    target_label=target,
                    output_dir=out_dir,
                    box_threshold=box_threshold,
                    text_threshold=text_threshold,
                    min_final_score=min_score,
                    aoi_id=aoi_id,
                )
                mask_path = res["mask_path"]
                t_clean = time.perf_counter()
                engine_used = cleaning_mode
                if cleaning_mode == "grass":
                    cleaner = GrassTopologyCleaner()
                    gpkg_path = out_dir / f"{target.replace(' ', '_')}_cleaned.gpkg"
                    records = cleaner.clean_mask_geotiff(mask_path, gpkg_path, utm_epsg=int(utm_epsg))
                    engine_used = cleaner.last_engine_used
                    if cleaner.last_fallback_reason:
                        warnings.append(f"GRASS fallback triggered ({cleaner.last_fallback_reason}); used {engine_used}.")
                else:
                    with rasterio.open(mask_path) as src:
                        mask_data = src.read(1)
                        transform = src.transform
                    records = PythonTopologyCleaner.clean_mask(mask_data, transform, mode="python_morph")
                    engine_used = "python_morph"
                cleaning_sec = round(time.perf_counter() - t_clean, 3)

                cache_hash = compute_extraction_cache_hash(
                    aoi_id=aoi_id,
                    class_label=target,
                    extraction_mode="terrasql_hybrid",
                    cleaning_mode=cleaning_mode,
                    imagery_id=active_imagery_id,
                    model_signature=DEFAULT_MODEL_SIGNATURE,
                    box_threshold=box_threshold,
                    text_threshold=text_threshold,
                    min_score=min_score,
                )

                self.ingestor.ingest_features(
                    aoi_id=aoi_id,
                    class_label=target,
                    extraction_mode="terrasql_hybrid",
                    cleaning_mode=cleaning_mode,
                    cleaned_records=records,
                    utm_epsg=int(utm_epsg),
                    confidence=res.get("mean_confidence", 0.85),
                    remoteclip_prob=res.get("mean_remoteclip_prob"),
                    gdino_score=res.get("mean_gdino_score"),
                    inference_sec=res.get("inference_sec", 0.0),
                    cleaning_sec=cleaning_sec,
                    detections_meta=res.get("detections"),
                    imagery_id=active_imagery_id or None,
                    cache_hash=cache_hash,
                    engine_used=engine_used,
                    box_threshold=box_threshold,
                    text_threshold=text_threshold,
                    min_score=min_score,
                    project_id=project_id,
                )
        return warnings
