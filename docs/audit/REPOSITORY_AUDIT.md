# TerraSQL 2.0 Repository Audit

## 1. Audit Scope and Methodology

An independent line level inspection of the entire TerraSQL 2.0 repository was performed on 2026-12-09/10 across all first party source files, excluding virtual environments (`.venv`), package caches (`node_modules`), binary model weights (`checkpoints`), build outputs (`dist`), and test report folders.
Total first party files enumerated cleanly on disk: `203` files (tracked in [repo_files.txt](file:///c:/Projects/GIS/docs/audit/evidence/repo_files.txt)).

## 2. Runtime and Database Inventory Verified on Disk

- **Python Runtime:** `3.11.9` in `.venv`
- **Node Tooling:** `v24.19.0` (`npm 11.17.0`)
- **Database:** PostgreSQL `16` + PostGIS `3.4.3` container `terrasql_postgis` (`alembic_version`: `0003_sync_cache_imagery_ids`)
- **Redis Broker & Mutex:** `redis:7-alpine` container `terrasql_redis` (`connected=True`)
- **GPU Hardware:** `NVIDIA GeForce RTX 3050 Laptop GPU` (`4095.5 MB` VRAM, CUDA active)
- **GRASS GIS Executable:** `C:\Users\ASUS\AppData\Local\Programs\OSGeo4W\bin\grass85.bat` (auto detected)
- **Checkpoints on Disk:** `checkpoints/models--chendelong--RemoteCLIP/...` (GroundingDINO and SAM resolve from HuggingFace local cache)
- **Persistent PostGIS Counts Preserved:** `aois` (3), `vlm_extracted_features` (401), `extraction_cache_log` (4), `osm_buildings` (672), `osm_roads` (364), `osm_waterways` (13), `imagery_assets` (2), `projects` (2), `users` (1), `jobs` (5), `conversations` (2), `messages` (8), `audit_logs` (109), plus `eval_rq2_*` benchmark tables.

## 3. Inspected Module Groups (100% Coverage)

| Domain | Directories / Files Inspected | Verification Scope |
|---|---|---|
| **Database & Schema Migrations** | `db/__init__.py`, `db/connection.py`, `db/schema.sql`, `migrations/env.py`, `migrations/versions/0001..0003` | Complete line inspection, Alembic state, role grants |
| **Auth & Security** | `src/auth/{security,dependencies}.py`, `src/api/deps.py`, `src/config.py`, `src/agent/sql_guard.py` | Complete line inspection, JWT lifecycle, RBAC, AST firewall |
| **FastAPI Routes** | `src/api/main.py`, `src/api/v1_compat.py`, all 16 files under `src/api/v2/` (73 routes total) | Complete endpoint to DB call chain tracing |
| **Ingestion & Imagery** | `src/ingestion/{aoi_service,crs_utils,geocoder,osm_loader,stac_fetcher,stac_search,tms_fetcher,validators}.py`, `src/imagery/{spectral,tiler}.py` | Complete inspection of upload checks, UTM math, STAC, raster IO |
| **Vision & Topology** | `src/vision/{cache_utils,detection_service,gdino_sam_detector,hybrid_extractor,remoteclip_scorer,tiled_inference,vram_manager}.py`, `src/topology/{grass_cleaner,grass_worker_script,postgis_ingestor,python_cleaner}.py` | Sequential FP16 pass trace, cache hashing, GRASS CLI worker |
| **Agent, Spatial & Services** | `src/agent/{association_miner,llm_client,orchestrator,query_planner,schemas,sql_generator,terra_ai,tools}.py`, `src/spatial/{vector_ops,advanced_ops}.py`, `src/services/{exporter,report_generator}.py`, `src/workers/{celery_app,job_store,locks,tasks}.py` | Spatial tool SQL/math audit, exporters, PDF generation, Celery queues |
| **React TypeScript Frontend** | All 43 files under `frontend/src/`, `frontend/vite.config.ts`, `frontend/e2e/terrasql.spec.ts`, `frontend/index.html` | Control inventory, state stores, API wiring, error handling |
| **Tests, Scripts & DevOps** | 16 Python test files (`tests/`), 7 scripts (`scripts/`), 5 eval scripts (`evaluation/`), 3 Kaggle scripts (`kaggle/`), `ui/app.py`, Docker/Nginx/`.env.example`/`requirements.txt` | Assertion quality, disk/DB leaks, container parity |

## 4. Architectural Gaps and Disconnected Features Found

1. **Disjoint Layer & Project Models Between UI and Backend:** `LeftSidebar` and `useWorkspaceStore` manage hardcoded core layer states and opacity/colors locally while ignoring `builtin_layers` metadata returned by `GET /api/v2/layers/{aoi_id}`. `TopBar` project switching only sets local React state rather than scoping AOIs or loading saved `workspace_state`.
2. **Broken Celery Task Wiring on AOI Ingestion (`P1`):** `POST /api/v2/aois` omits `celery_task_name="src.workers.tasks.run_aoi_ingestion_task"`, so even under `WORKER_MODE=celery`, AOI ingestion never routes to `worker_cpu`.
3. **Analysis Controls Disconnected from Parameter Inputs:** `SpatialAnalysisPanel` exposes `viewshed`, `line_of_sight`, `shortest_path`, `zonal_statistics`, and `multi_criteria_suitability` in the dropdown without rendering required inputs (`observer_lon`, `observer_lat`, `target_lon`, `target_lat`, etc.), causing backend `KeyError` HTTP 500 errors.
4. **Cross Route Map Snapshot Loss:** `ExportsPage` reads `window.__terrasqlCaptureMap()`, which `CesiumMapView` unmounts and deletes when navigating away from `/`, causing PNG capture to always fail and reports on `/exports` to always omit map imagery.
5. **Dead Code and Unused Definitions:**
   - Backend: `src/ingestion/crs_utils.py` helpers `get_transformer`, `reproject_geometry`, `calculate_area_sqm` have zero external callers; `src/workers/celery_app.py:29` routes a nonexistent `run_spatial_analysis_task`; `.env.example` declares unread `STAC_API_URL`.
   - Frontend: `useJobsQuery` (`hooks/useTerraData.ts`), `apiClient.getMe`, `photorealisticTilesEnabled` (`useWorkspaceStore.ts`), and `"analytics" | "activity"` tabs (`BottomDrawerTab` type) are unused/unimplemented; `BottomDrawer` lacks a height drag handle for `setBottomDrawerHeight`.
6. **Filesystem and Database Test Pollution on Disk:** Automated scan confirmed leftover artifacts in the repo from prior test/eval runs (`data/uploads/pytest_det_*`, `data/uploads/pytest_aoi_*`, `data/uploads/pytest_ms_*`, `outputs/pytest_ms_*`, uncleaned `pytest_phase9_user` in `users`, and `audit_logs` records on `houston_tanks`).
