# TerraSQL Repository Audit (TerraSQL 1.0 to 2.0 Baseline)

Date: 2026-12-09
Baseline Status: All 30 baseline pytest checks pass cleanly (30 passed, 4 warnings in 153.96s).

## 1. Environment and Infrastructure Audit

### Workstation Hardware and Core Tooling
- Operating System: Windows 11 AMD64
- CPU: AMD Ryzen 7
- System Memory: 15.26 GB RAM
- Local GPU: NVIDIA GeForce RTX 3050 Laptop GPU (4.0 GB VRAM, PyTorch `2.6.0+cu124`)
- Python Runtime: `3.11.9` inside `.venv`
- Node Tooling: Node `v24.19.0`, npm `11.17.0`
- Container Runtime: Docker running PostgreSQL 16 + PostGIS 3.4 container `terrasql_postgis` on port `5432` (with local `redis:7-alpine` image available)
- GRASS GIS Binary: `C:\Users\ASUS\AppData\Local\Programs\OSGeo4W\bin\grass85.bat` (detected on workstation, not installed on system PATH)

### Verified Live PostGIS Data State
- Existing tables (`db/schema.sql`): `aois`, `osm_waterways`, `osm_roads`, `osm_buildings`, `vlm_extracted_features`, `extraction_cache_log`.
- Preloaded real AOIs:
  - `houston_tanks`: `EPSG:32615`, `0.60 m/px`, 11 waterways, 94 roads, 194 buildings, **83** real extracted `storage tank` polygons (`python_morph`).
  - `bengaluru_peenya`: `EPSG:32643`, `0.58 m/px`, 2 waterways, 270 roads, 478 buildings, **213** real `warehouse` polygons and **105** real `industrial building` polygons (`python_morph`).
  - `test_gulf_solar`: Empty boundary row created by `tests/test_phase5_api_e2e.py::test_api_create_aoi`.
- Preserved scientific evaluation artifacts in `outputs/` and `data/kaggle_outputs/`: RQ1 LoveDA & DIOR CSVs and figures, RQ2 real & stress topology CSV and figure, RQ3 Text to PostGIS & SQLGuard CSV and figure.

---

## 2. Verified Functional Pipeline Audit

### Working Components
1. Open vocabulary sequential FP16 vision engine (`src/vision/`): `GroundingDINORunner`, `SAMRunner`, `RemoteCLIPScorer`, and `TiledInferenceEngine` successfully stay below 1.8 GB VRAM using `free_vram()` cleanup between stages.
2. Topology cleaners (`src/topology/`): `PythonTopologyCleaner` (`raw` and `python_morph`) and `GrassTopologyCleaner` (with headless GRASS GIS 8.5 worker `grass_worker_script.py` + Python fallback) generate valid simplified polygons.
3. Database security baseline (`db/schema.sql`, `db/connection.py`, `src/agent/sql_guard.py`): Dual role connection (`terrasql_admin` and read only `terrasql_reader`) plus `sqlglot` AST firewall rejecting DDL/DML mutations, stacked statements, comment injection, unapproved tables, and metric functions on `geom_4326`.
4. Ingestion utilities (`src/ingestion/`): `crs_utils.py`, `osm_loader.py` (OSMnx 2.x with direct Overpass fallback), `stac_fetcher.py` (Microsoft Planetary Computer NAIP), and `tms_fetcher.py` (Esri World Imagery TMS).
5. Benchmarks & scripts (`evaluation/`, `kaggle/`): All evaluation harnesses execute and verify against PostgreSQL and saved Kaggle outputs.

---

## 3. Verified Technical Debt, Bugs, and Security Gaps

All 17 issues listed for remediation were audited directly against repository source files:

1. **Hardcoded UTM `EPSG:32615` fallback in agent extraction path**
   - File: `src/agent/orchestrator.py` (line 138)
   - Finding: Falls back to `32615` when database lookup misses instead of computing UTM dynamically from coordinates via `get_utm_epsg()`.
2. **Coordinate and projection handling limitations for non Houston AOIs**
   - Files: `src/api/main.py` (lines 108 to 112), `src/topology/postgis_ingestor.py` (line 117), `src/ingestion/osm_loader.py`
   - Finding: Cross AOI or custom CRS uploads lack projection validation, and `osm_loader.py` can fail silently without clipping or validating geometry collection components cleanly.
3. **Missing scalar and tabular query results in API responses**
   - Files: `src/agent/orchestrator.py` (lines 51 to 78), `src/agent/schemas.py` (lines 52 to 65)
   - Finding: Rows returned from PostgreSQL without a `geojson` column (such as `COUNT`, `SUM`, `AVG`, `MIN`, `MAX`, `GROUP BY`) are discarded. `PipelineResponse` lacks `columns` and `rows` tabular fields.
4. **Partial class label cache matching without mode or parameters**
   - File: `src/agent/query_planner.py` (lines 55 to 73)
   - Finding: `_check_vlm_needed` runs `WHERE aoi_id = :aoi_id AND class_label ILIKE '%' || target || '%'`, matching wrong classes and ignoring `cleaning_mode`, `extraction_mode`, thresholds, model IDs, and imagery versions.
5. **Failure to cache successful zero detection operations**
   - File: `src/agent/query_planner.py` (lines 60 to 73)
   - Finding: Checks `vlm_extracted_features` instead of `extraction_cache_log`, causing repeated full GPU scans whenever an object class legitimately returns `feature_count = 0`.
6. **Incomplete cache key identity**
   - File: `db/schema.sql` (lines 71 to 84)
   - Finding: `extraction_cache_log` unique key `(aoi_id, class_label, extraction_mode, cleaning_mode)` lacks `imagery_id` (or source raster hash), model identifiers, and inference threshold settings.
7. **Hardcoded spatial association distance**
   - File: `src/agent/orchestrator.py` (line 86)
   - Finding: Calls `mine_rules(..., distance_meters=500.0)` regardless of query predicates (e.g. `150m`, `300m`, `1000m`).
8. **Support and confidence statistics with identical denominators**
   - File: `src/agent/association_miner.py` (lines 70 to 71, 101 to 106)
   - Finding: `supp = round((cnt / total_target_cnt) * 100.0, 1)` and `conf = supp` report identical values instead of distinguishing joint support over AOI universe vs conditional confidence $P(B \mid A)$ vs lift and numerator/denominator counts.
9. **Loss of per object confidence and crop metadata during vectorization**
   - Files: `src/vision/tiled_inference.py` (lines 235 to 246), `src/topology/postgis_ingestor.py` (lines 86 to 88, 121 to 122)
   - Finding: Merging all detection masks into one binary array drops per instance GroundingDINO score, RemoteCLIP probability, fused score, and bounding box crop metadata. `PostGISTopologyIngestor` writes identical average scalar scores onto every row.
10. **Duplicate SQL execution via redundant `EXPLAIN ANALYZE`**
    - File: `src/agent/sql_generator.py` (lines 129 to 143)
    - Finding: Executes `sql_query` twice (`execute` followed by `EXPLAIN (ANALYZE, FORMAT JSON)`), doubling database latency without exposing the plan in `SQLResponse`.
11. **Incomplete custom AOI ingestion**
    - File: `src/api/main.py` (lines 96 to 132)
    - Finding: `POST /api/aois/create` writes an empty `aois` row (`raster_path=''`) with zero imagery fetch and zero OSM layer ingestion.
12. **Machine specific GRASS GIS path**
    - File: `src/config.py` (line 37)
    - Finding: Defaults `GRASS_BIN` to `C:\Users\ASUS\AppData\Local\Programs\OSGeo4W\bin\grass85.bat`, failing across other Windows user accounts and Linux containers.
13. **Incomplete map layer exposure**
    - File: `ui/app.py`
    - Finding: Exposes only AOI boundary, waterways, and last query GeoJSON; omits OSM roads, OSM buildings, multi class VLM layers, analytical result layers, and local raster tile overlays.
14. **Synchronous long running inference blocking API and UI**
    - Files: `src/api/main.py`, `src/agent/orchestrator.py`
    - Finding: VLM extraction blocks HTTP `POST /api/query` for 90 to 180+ seconds with no job ID, stage progress, cancellation, or retry support.
15. **Inadequate error handling across API and ingestion**
    - Files: `src/api/main.py`, `src/ingestion/osm_loader.py`
    - Finding: Unhandled exceptions produce opaque HTTP 500 traces; OSM ingestion failures print warnings and appear indistinguishable from genuinely empty regions.
16. **Missing schema migrations**
    - Files: `db/schema.sql`, `db/connection.py`
    - Finding: No Alembic setup exists to evolve existing PostGIS tables non destructively while keeping user data safe.
17. **No GPU execution lock or concurrency guard**
    - Files: `src/vision/`, `src/topology/postgis_ingestor.py`
    - Finding: Concurrent requests on the 4 GB RTX 3050 can allocate co resident models and trigger CUDA OOM errors or race conditions during cache replacement.

### Additional Security and Multi Tenancy Gaps for TerraSQL 2.0
- No user authentication, JWT session handling, password hashing, or project ownership enforcement.
- Unrestricted wildcard CORS (`allow_origins=["*"]` with `allow_credentials=True`) in `src/api/main.py`.
- No AOI ownership boundary verification inside SQL generation or database queries.
- No rate limiting, upload archive validation (zip slip checks for Shapefiles), or structured security audit logging.
