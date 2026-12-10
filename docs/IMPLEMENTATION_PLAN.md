# TerraSQL 2.0 Implementation Plan

This 10 phase engineering roadmap guides the incremental upgrade from TerraSQL 1.0 to TerraSQL 2.0 while preserving all existing data, evaluation scripts, and passing regression suites.

## Phase 1: Repository Audit, Architecture, Backend Correctness, and Security Fixes
- Establish repository documentation in `docs/`.
- Introduce Alembic migrations (`alembic.ini`, `migrations/`) supporting non destructive upgrades of live PostGIS tables and adding TerraSQL 2.0 platform tables (`users`, `projects`, `project_members`, `imagery_assets`, `gis_layers`, `jobs`, `conversations`, `messages`, `saved_queries`, `bookmarks`, `audit_logs`).
- Fix all 17 verified bugs: dynamic UTM resolution everywhere, per instance confidence/score/crop propagation through topology vectorization, enhanced `extraction_cache_log` identity (including `cache_hash`, `imagery_id`, `model_config`, `box_threshold`, `text_threshold`, `min_score`, and zero detection caching), distinct `pipeline_response.rows`/`columns`/`scalar_result`, single query SQL execution (optional `EXPLAIN` plan without double execution), dynamic association distance & separate Support/Confidence/Lift denominators, portable GRASS GIS auto detection, strengthened `SQLGuard` + AOI scoping, bounded CORS, safe error handling.
- Add comprehensive backend unit and regression tests covering every bug fix and security edge case.

## Phase 2: React Frontend Foundation and Typed API Integration
- Scaffold `frontend/` with Vite, React, TypeScript (strict), Tailwind CSS, shadcn/ui, Lucide React, React Router, Zustand, TanStack Query, and Apache ECharts.
- Configure strict OpenAPI to TypeScript API client/types workflow (`src/types/api.ts`) and API service layer with token auth handling, toast notifications, error boundaries, light/dark themes, keyboard command palette (`Cmd/Ctrl+K`), and desktop GIS studio layout shell (top bar, resizable left rail, main viewport, right Terra AI rail, collapsible bottom workspace drawer).

## Phase 3: Functional CesiumJS Map with 2D and 3D Modes and Geographical Layers
- Integrate CesiumJS with proper asset copying, 3D Earth globe, 2D / 2.5D Columbus / 3D SceneMode transitions, OpenStreetMap/Esri basemap providers with clear attribution, optional Cesium Ion / terrain provider abstractions with graceful fallback when unconfigured, fly to animations, cursor lat/lon/elevation readout, scale indicator, compass, measurement tools (distance, area, perimeter), drawing tools (rectangle, circle, polygon), GeoJSON & AOI rendering, 3D building extrusions (explicitly marking estimated vs measured heights), elevation profile chart, and map bookmarks.

## Phase 4: Global AOI Creation and Geographical Ingestion
- Replace hardcoded demo AOIs with configurable global place search (Nominatim geocoding provider + lat/lon jump), map drawn / custom bbox AOI creation, automatic UTM calculation, STAC search (Microsoft Planetary Computer NAIP & Sentinel 2 with date/cloud/resolution filters), OSMnx live vector ingestion, GeoTIFF/GeoJSON/KML/Shapefile ZIP/GeoPackage validated uploads, `rio-tiler` raster tile & preview endpoint, and durable AOI ingestion progress tracking.

## Phase 5: Asynchronous AI Detection and Topology Processing
- Wire Redis + Celery worker architecture (plus embedded Windows thread worker fallback with strict GPU mutex for 4 GB VRAM safety).
- Implement `/api/v2/jobs` endpoints with SSE live progress, cancellation, retry, and persistent job state.
- Upgrade vision inference to support multi class prompts, custom categories, configurable thresholds, crop image inspection API, per instance GroundingDINO + RemoteCLIP + fused scores, batch inference, cache invalidation, manual polygon editing / add / delete endpoints, detection review workflow, and explicit engine labeling (`python_morph` vs `grass`).

## Phase 6: Conversational Terra AI Assistant
- Persist multi turn conversations and messages in PostgreSQL.
- Implement streaming SSE Terra AI endpoint with typed validated GIS tools (`search_location`, `create_aoi`, `list_layers`, `detect_objects`, `filter_features`, `query_spatial_database`, `create_buffer`, `calculate_area`, `calculate_distance`, `find_nearest_features`, `intersect_layers`, `compare_imagery`, `generate_statistics`, `highlight_features`, `fly_to_location`, `export_results`).
- Add contextual awareness (selected AOI, visible layers, selected feature IDs), follow up reference resolution, confirmation gates for expensive GPU detection jobs, SQL/plan inspection, and automated map highlighting.

## Phase 7: Professional GIS Spatial Analysis Tools
- Implement `src/spatial/` engine using PostGIS, Shapely, GDAL/Rasterio, and GRASS GIS 8: Buffer, Intersection, Union, Difference, Clip, Dissolve, Spatial Join, Topological predicates (Within, Contains, Overlaps, Touches), Nearest Neighbor, Distance, Area, Perimeter, Centroid, Bounding Box, Filtering, Density / Heatmap / Clustering, Terrain Slope, Aspect, Elevation Profile, Viewshed (DEM checked), Line of Sight, Shortest Path Network Routing & Service Areas (routable graph checked), Zonal Statistics, and Multi Criteria Suitability Analysis.
- Persist outputs as reusable `gis_layers` in PostGIS and expose dedicated parameter forms in the frontend + Terra AI tools.

## Phase 8: Historical Imagery and Remote Sensing Analysis
- Implement STAC temporal search by date range and cloud cover, multi date AOI imagery asset storage, `rio-tiler` band listing, RGB / False Color IR composites, scientific spectral index computation (`NDVI`, `NDWI`, `NDBI`) strictly guarded by band availability checks, before and after imagery comparison + Cesium swipe split view, and change detection (vegetation/water/building change) with full acquisition metadata and limitations reporting.

## Phase 9: Analytics, Reports, Authentication, and Project Management
- Implement full JWT + bcrypt authentication (`/api/v2/auth/register`, `login`, `me`), user owned projects, project sharing with `viewer`/`editor`/`owner` RBAC enforcement on all backend endpoints, saved queries, annotations, recent projects, and security activity audit logs.
- Build dedicated Analytics workspace with Apache ECharts connected directly to real PostGIS aggregation queries, interactive attribute table with chart to map and map to chart cross filtering, and real export generators (`GeoJSON`, `GeoPackage`, `Shapefile`, `KML`, `CSV`, `Excel .xlsx`, `GeoTIFF`, map screenshot export, and structured `PDF` & `HTML` reports via `reportlab`).

## Phase 10: Testing, Performance Optimization, Deployment, and Documentation
- Complete comprehensive backend unit, API integration, migration, CRS, cache, job, RBAC, and SQLGuard adversarial test suites; frontend TypeScript/Vitest component tests; and Playwright end to end workflow tests.
- Update `docker-compose.yml` with Redis, API, CPU worker, GPU worker (profiled), and Frontend web service; finalize Windows and Linux startup scripts and documentation (`README.md`, `docs/API_REFERENCE.md`, `docs/PROGRESS.md`).
