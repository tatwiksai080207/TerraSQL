# TerraSQL 2.0 AI Inference Audit

Verification based on source inspection of `src/vision/` and `src/topology/` plus isolated **live uncached execution** against an uncached `640x640` crop of [houston_tanks.tif](file:///c:/Projects/GIS/data/aois/houston_tanks.tif) on the workstation GPU ([step4_ai_grass_gis_audit.json](file:///c:/Projects/GIS/docs/audit/evidence/step4_ai_grass_gis_audit.json)).

## 1. Real Uncached Inference Verification (RTX 3050 Laptop GPU)

- **Models Executed:** `IDEA-Research/grounding-dino-base` (FP16), `facebook/sam-vit-base` (FP16), `chendelong/RemoteCLIP` (`ViT-L-14`, FP16)
- **Qualitative Evidence:** [audit_uncached_detection_overlay.png](file:///c:/Projects/GIS/docs/audit/evidence/audit_uncached_detection_overlay.png)
- **Pass by Pass Execution Observed:**
  1. Tiled image slicing: `640x640` raster split into 4 overlapping `512x512` tiles (`overlap=96px`).
  2. Pass 1 (`GroundingDINORunner`): loaded `455 MB` VRAM (peaked `1267 MB` during forward pass), proposed `36` candidate bounding boxes across all 4 tiles, unloaded cleanly back to `8 MB` allocated.
  3. Pass 2 (`SAMRunner`): loaded `195 MB` VRAM (peaked `1785 MB`), segmented candidate boxes in chunks, unloaded back to `8 MB`.
  4. Pass 3 (`RemoteCLIPScorer`): loaded `834 MB` VRAM (`RemoteCLIP-ViT-L-14.pt`), computed dual crop (tight + 1.5x context) positive vs negative cosine softmax probabilities, unloaded back to `8 MB`.
  5. Pass 4 (`TiledInferenceEngine` post processing): applied global Geo NMS, fused confidence (`0.4 * gdino + 0.6 * clip`), generated **4 surviving detections**, stitched georeferenced mask in **33.783s**, and saved **4/4** individual `256x256` crop PNGs.
- **Peak GPU Telemetry:** `1784.6 MB` max allocated, `2386.0 MB` max reserved (within 4095.5 MB hardware budget).
- **Per Object Metadata Trace:** PostGIS ingested **4/4** detections cleanly with **4 unique `confidence` values** and **4 unique `remoteclip_prob` values** (no scalar constant overwrite).
- **Zero Detection Caching:** Uncached query `"windmill turbine tower"` produced `0` detections, stored `feature_count = 0` in `extraction_cache_log`, and re planned via `QueryPlanner._check_vlm_needed()` cleanly with `requires_vlm = False` and `zero_detection_targets = ["windmill turbine tower"]`.

## 2. Live Defects Discovered in Vision and Caching

| Defect ID | Severity | Observation & Root Cause | Fix Target |
|---|---|---|---|
| AI 1 | **P1** | **Sentinel 2 `uint16` TypeError Crash:** Running `TiledInferenceEngine.run_on_geotiff` against a `uint16` GeoTIFF (`0..4000` reflectance) crashed at `tiled_inference.py:120` with `TypeError: Cannot handle this data type: (1, 1, 3), <u2`. | Percentile/range normalize non `uint8` bands safely to `uint8` RGB before creating `PIL.Image` (and similarly in `hybrid_extractor.py`). |
| AI 2 | **P1** | **Cache Coherency & Incomplete Hash Scope:** `postgis_ingestor.py:171-177` replaces `vlm_extracted_features` rows by `(aoi_id, class_label, cleaning_mode)` while preserving historical `cache_hash` rows in `extraction_cache_log`, and `compute_extraction_cache_hash` omits `simplify_tol`, `min_area_sqm`, and `global_nms_iou`. | Delete stale cache log entries for overwritten `(aoi_id, class_label, cleaning_mode)` or scope `vlm_extracted_features` reads by active hash, and include all inference/cleaning parameters in hash calculation. |
| AI 3 | **P1** | **Non UTM GeoTIFF Vision Polygonization Bug:** If an uploaded GeoTIFF uses geographic CRS (`EPSG:4326`), `tiled_inference.py` and `PythonTopologyCleaner`/`GrassTopologyCleaner` output degree geometries that `postgis_ingestor.py` treats as metric UTM. | Reproject non UTM masks or vectorized geometries into `EPSG:{utm_epsg}` prior to metric cleaning, area computation, and PostGIS ingestion. |
| AI 4 | **P2** | **Sequential Fallback in GRASS Detection Cache:** `detection_service.py` records `cleaning_mode='grass'` in DB/cache even if GRASS fell back to `python_morph_fallback`. | Record effective engine transparently in cache & feature metadata without disguising Python fallback as `'grass'`. |
| AI 5 | **P2** | **Synchronous Orchestrator Overrides Config:** `GeoAgentOrchestrator._trigger_vlm_extraction` instantiates `TiledInferenceEngine()` with default literals instead of `settings.*` model/batch config (`orchestrator.py:247`). | Initialize `TiledInferenceEngine` strictly from `settings.*` values consistently with `detection_service.py`. |
