from __future__ import annotations
import json
import time
from pathlib import Path
from typing import Optional, Dict, Any, List

from src.agent.schemas import QueryPlan, PipelineResponse
from src.agent.query_planner import QueryPlanner
from src.agent.sql_generator import SQLGenerator
from src.agent.association_miner import SpatialAssociationRuleMiner
from src.topology.postgis_ingestor import PostGISTopologyIngestor
from src.topology.python_cleaner import PythonTopologyCleaner
from src.topology.grass_cleaner import GrassTopologyCleaner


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
    ) -> PipelineResponse:
        """Execute end-to-end user query pipeline."""
        start_time = time.perf_counter()

        # Step 1: Decompose query into QueryPlan
        plan = self.planner.plan(user_query, aoi_id)
        print(f"[Orchestrator] Decomposed query: OSM={plan.known_osm_layers}, VLM={plan.unmapped_vlm_targets}, VLM_needed={plan.requires_vlm}")

        # Step 2: On-demand VLM extraction if unmapped targets are missing from database
        if plan.requires_vlm:
            self._trigger_vlm_extraction(aoi_id, plan.unmapped_vlm_targets, cleaning_mode)

        # Step 3: Text-to-PostGIS SQL generation with SQLGuard and self-healing loop
        sql_resp = self.sql_gen.generate_and_execute(plan)

        # Step 4: Build GeoJSON FeatureCollection
        features: List[Dict[str, Any]] = []
        for row in sql_resp.rows:
            geom_dict = None
            props = {}
            # First pass: find geometry (prefer column named 'geojson' or ending with '_geojson')
            for k, v in row.items():
                if "geojson" in k.lower() and isinstance(v, str) and not geom_dict:
                    try:
                        parsed = json.loads(v)
                        if isinstance(parsed, dict) and "type" in parsed and "coordinates" in parsed:
                            geom_dict = parsed
                    except Exception:
                        pass
                elif k not in ("geom_utm", "geom_4326"):
                    props[k] = v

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

        # Step 5: Mine Module 1 Spatial Association Rules
        target_label = plan.unmapped_vlm_targets[0] if plan.unmapped_vlm_targets else "feature"
        rules = self.miner.mine_rules(
            aoi_id=aoi_id,
            target_label=target_label,
            reference_layers=plan.known_osm_layers or ["osm_waterways", "osm_roads"],
            distance_meters=500.0,
        )

        elapsed_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

        return PipelineResponse(
            query=user_query,
            aoi_id=aoi_id,
            plan=plan,
            sql=sql_resp.sql,
            row_count=sql_resp.row_count,
            execution_time_ms=elapsed_ms,
            total_latency_ms=elapsed_ms,
            llm_latency_ms=sql_resp.llm_latency_ms,
            postgis_latency_ms=sql_resp.postgis_latency_ms,
            geojson=geojson_payload,
            association_rules=rules,
        )

    def _trigger_vlm_extraction(
        self,
        aoi_id: str,
        unmapped_targets: List[str],
        cleaning_mode: str,
    ) -> None:
        """Trigger on-demand tiled vision extraction and PostGIS ingestion."""
        # Find AOI raster
        possible_paths = [
            Path(f"data/aois/{aoi_id}.tif"),
            Path(f"data/aois/{aoi_id}/{aoi_id}.tif"),
        ]
        raster_path = None
        for p in possible_paths:
            if p.exists():
                raster_path = p
                break

        if not raster_path:
            print(f"[Orchestrator] Warning: GeoTIFF for AOI '{aoi_id}' not found. Cannot run VLM extraction.")
            return

        from src.vision.tiled_inference import TiledInferenceEngine

        engine = TiledInferenceEngine()
        out_dir = Path("outputs") / aoi_id

        for target in unmapped_targets:
            print(f"[Orchestrator] Running VLM extraction for '{target}' on {raster_path}...")
            res = engine.run_on_geotiff(
                geotiff_path=raster_path,
                target_label=target,
                output_dir=out_dir,
            )
            mask_path = res["mask_path"]
            # Clean and ingest
            if cleaning_mode == "grass":
                cleaner = GrassTopologyCleaner()
                gpkg_path = out_dir / f"{target}_cleaned.gpkg"
                records = cleaner.clean_mask_geotiff(mask_path, gpkg_path, utm_epsg=32615)
            else:
                import rasterio
                with rasterio.open(mask_path) as src:
                    mask_data = src.read(1)
                    transform = src.transform
                records = PythonTopologyCleaner.clean_mask(mask_data, transform, mode="python_morph")

            self.ingestor.ingest_features(
                aoi_id=aoi_id,
                class_label=target,
                extraction_mode="terrasql_hybrid",
                cleaning_mode=cleaning_mode,
                cleaned_records=records,
                utm_epsg=32615,
            )
