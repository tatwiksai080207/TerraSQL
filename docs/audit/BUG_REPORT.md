# TerraSQL 2.0 Master Defect Log and Remediation Status

All defects below were independently verified by source inspection, live API exploit probes, uncached AI/GRASS/GIS execution, background worker/LLM tests, or live Chrome browser inspection, followed by targeted remediation and re-verification in Steps 7 and 8.

## P0 Blockers

1. **BUG-01 [RESOLVED]: Production Bundle Crashes CesiumJS SkyBox Rendering (`frontend/vite.config.ts`)**
   - Evidence Before: [`prod_01_workspace_3d_dark_1920.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_01_workspace_3d_dark_1920.png) threw `InvalidStateError: The source image could not be decoded.` (`cesium-widget-errorPanel`).
   - Root Cause: `viteStaticCopy` nested assets under `dist/cesiumStatic/node_modules/cesium/Build/Cesium/`.
   - Remediation Verified: Replaced with flat `copyCesiumStaticOnBuild()` Vite hook outputting `Assets`, `ThirdParty`, `Widgets`, and `Workers` directly under `dist/cesiumStatic/`. Re-verified via [`prod_after_01_workspace_3d_dark_1920.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_after_01_workspace_3d_dark_1920.png) (`0` console errors, `0` page errors).

## P1 Critical Security, Pipeline, and Data Integrity Bugs

2. **BUG-02 [RESOLVED]: SQLGuard Tenant Isolation Bypass via OR and UNION Branches (`src/agent/sql_guard.py`)**
   - Remediation Verified: Enforced per `SELECT` branch conjunctive `WHERE aoi_id` validation across `exp.And`/`exp.Or`/`UNION` subtrees. Verified by `run_api_security_audit.py` (`37/37`) and `tests/test_audit_regressions.py`.
3. **BUG-03 [RESOLVED]: Unauthenticated STAC Scene Ingestion Allowed (`src/api/v2/imagery.py`)**
   - Remediation Verified: Enforced `Depends(get_current_user)` and `check_aoi_access(..., require_write=True)`. Verified (`401`/`403` in `test_audit_regressions.py` and `37/37` security suite).
4. **BUG-04 [RESOLVED]: Sentinel-2 uint16 GeoTIFF Crash in AI Detection (`src/vision/tiled_inference.py`)**
   - Remediation Verified: Normalized non `uint8` bands to `0..255` `uint8` RGB safely via `p2..p98` scaling. Covered in `test_uint16_geotiff_detection_normalization_and_cache_hash_consistency`.
5. **BUG-05 [RESOLVED]: Stale Extraction Cache Overwritten Incorrectly (`src/vision/cache_utils.py`, `src/topology/postgis_ingestor.py`, `src/vision/detection_service.py`)**
   - Remediation Verified: Included `simplify_tol`, `min_area_sqm`, and `global_nms_iou` in cache identity hashing cleanly when customized, and cleared outdated cache log rows when features are overwritten inside transaction advisory locks.
6. **BUG-06 [RESOLVED]: AOI Ingestion Silent Success on Failed STAC and Missing Celery Task Metadata (`src/ingestion/aoi_service.py`, `src/api/v2/aois.py`, `src/workers/tasks.py`, `src/ingestion/osm_loader.py`)**
   - Remediation Verified: Propagated `celery_task_name`, wrapped task failures with `fail_job()`, marked failed explicit STAC pulls as `'failed'`, and stripped `"nan"` OSM strings to `NULL`.
7. **BUG-07 [RESOLVED]: Mobile Viewport Collapses Map Canvas to Zero Width (`frontend/src/app/pages/WorkspacePage.tsx`, `LeftSidebar.tsx`, `RightAssistantRail.tsx`, `TopBar.tsx`)**
   - Remediation Verified: Responsive drawer overlay and breakpoint collapse at `< 1024 px` / `< 768 px`, plus mobile/tablet hamburger navigation menu. Re-verified in [`prod_after_12_vp_mobile.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_after_12_vp_mobile.png) and [`prod_after_12_vp_tablet_port.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_after_12_vp_tablet_port.png) plus Playwright E2E `390 x 844`.
8. **BUG-08 [RESOLVED]: 2D / 2.5D / 3D Scene Transitions Reset Camera to Full Globe (`frontend/src/features/map/CesiumMapView.tsx`)**
   - Remediation Verified: Captured cartographic viewport prior to morphing and restored target camera extent on `morphComplete`. Verified in [`prod_after_02_workspace_2d.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_after_02_workspace_2d.png) and [`prod_after_04_workspace_light_1920.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_after_04_workspace_light_1920.png).
9. **BUG-09 [RESOLVED]: Infrastructure Deployment Gaps (`frontend/nginx.conf`, `requirements.txt`, `src/config.py`)**
   - Remediation Verified: Added `client_max_body_size 100M;` to `nginx.conf`, pinned `torch`, `torchvision`, `networkx` in `requirements.txt`, and persisted local `.runtime_jwt_secret` when `.env` lacks an explicit key.

## P2 Major Functional, Spatial, and Authorization Defects

10. **BUG-10 [RESOLVED]: Unauthenticated Bookmark Write and Delete (`src/api/v2/bookmarks.py`, `tests/test_phase8_layers_bookmarks.py`)** -> Auth and owner enforcement verified.
11. **BUG-11 [RESOLVED]: Cross-Tenant AOI Coordinate Leak in `fly_to_location` Tool (`src/agent/tools.py`)** -> `check_aoi_access` enforced and verified.
12. **BUG-12 [RESOLVED]: Anonymous Conversation Enumeration (`src/api/v2/chat.py`)** -> Anonymous `GET /conversations` returns `[]` while preserving capability UUID continuity for explicit session IDs.
13. **BUG-13 [RESOLVED]: Project Collaborator Share Enumeration, Email Privacy, and Cascade Cleanup (`src/api/v2/projects.py`, `frontend/src/app/pages/ProjectsPage.tsx`)** -> Restricted sharing lookup to exact `username`, masked `members[].email` so non owner viewers and editors cannot read other collaborators' email addresses, added project deletion and collaborator listing controls in UI, and added regression test `test_project_members_email_privacy_enforced` (`tests/test_audit_regressions.py`).
14. **BUG-14 [RESOLVED]: Silent LLM 401 Fallback Masks Invalid API Key (`src/agent/sql_generator.py`)** -> Explicitly returns authentication error `SQLResponse(is_valid=False)` on `AuthenticationError` instead of falling back to offline counts.
15. **BUG-15 [RESOLVED]: Spatial Vector Output Raw WKB Hex Leak, Zero-Area Intersections, Broken Distinct-On, and Density Aliasing (`src/spatial/vector_ops.py`)** -> Removed raw `geom_utm` column from attribute maps, filtered 0-area edge touches, removed broken `DISTINCT ON (geom_utm)`, excluded noise from cluster hulls, implemented real `ST_SquareGrid` density counts, and parameterized distances safely.
16. **BUG-16 [RESOLVED]: Advanced Spatial Validation, Zonal CRS Reprojection, Collinear Service Area, Viewshed Density (`src/spatial/advanced_ops.py`)** -> Added `SpatialAnalysisValidationError` parameter checks, `zonal_statistics` CRS transform, buffered collinear service area corridors, and finer `5 deg` viewshed rays.
17. **BUG-17 [RESOLVED]: Security Hardening (`src/ingestion/validators.py`, `src/services/report_generator.py`, `src/api/deps.py`, `src/api/main.py`)** -> Stream byte cap against zip bombs, ReportLab XML escaping, `SlowAPIMiddleware`, and `Bearer` secret redaction all verified.
18. **BUG-18 [RESOLVED]: Frontend Control Parity (`SpatialAnalysisPanel.tsx`, `CesiumMapView.tsx`, `GlobalAoiModal.tsx`, `ExportsPage.tsx`, `RightAssistantRail.tsx`, `LeftSidebar.tsx`)** -> Added advanced tool form inputs, geocoded `hit.bbox` support and modal reset, `/api/v2/aois` async drawn AOI submission, stale layer/query cleanup, cached snapshot preservation across routes, non-GeoJSON tool table rendering, duplicate confirm prevention, and authenticated `.gpkg` downloads.
19. **BUG-19 [RESOLVED]: Floating Toolbar Collisions and Header Truncations (`CesiumMapView.tsx`, `TopBar.tsx`, `RightAssistantRail.tsx`)** -> Wrapped top floating map bars cleanly, fixed `+ New` button flex truncation, replaced hardcoded GPU label with live device name, and moved nav drawer breakpoint to `lg` so `768 px` tablet portrait stays collision-free.

## P3–P4 Validation, Scientific Evaluation, and Test Cleanup Bugs

20. **BUG-20 [RESOLVED]: HTTP 500 on Malformed BBox or Band Index (`src/api/v2/layers.py`, `src/api/v2/tiles.py`, `src/imagery/tiler.py`)** -> Returns clean HTTP `422` validation errors.
21. **BUG-21 [RESOLVED]: `evaluation/eval_rq3_text2sql.py` Success Check Tightened (`evaluation/eval_rq3_text2sql.py`)** -> Requires non-null execution and guard pass without modifying historical CSV benchmarks.
22. **BUG-22 [RESOLVED]: Legacy Streamlit Error Banner Accuracy (`ui/app.py`)** -> Reports actual `guard_error` / `execution_error` honestly.
23. **BUG-23 [RESOLVED]: Pytest Disk & DB Leakage and Toast Timer (`tests/test_phase9/10/13/14`, `Toaster.tsx`)** -> Verified clean empty temp directories and empty scratch `users` and `jobs` tables after full 66 test suite execution.
24. **BUG-24 [RESOLVED]: TopBar Breakpoint Crowding, BottomDrawer Mobile Clipping, and Missing Frontend Action Wiring (`TopBar.tsx`, `BottomDrawer.tsx`, `CesiumMapView.tsx`, `FeatureInspectorPopup.tsx`, `DetectionPanel.tsx`, `ImageryPanel.tsx`, `LeftSidebar.tsx`, `ProjectsPage.tsx`, `SettingsPage.tsx`, `RightAssistantRail.tsx`)** -> Moved secondary project/GPU pills to `2xl` breakpoints eliminating `1280 x 720` crowding, added scrollable single line drawer tabs fixing `390 px` clipping, added accessible `aria-label` tags on icon toolbar buttons, and wired manual feature add/edit/delete, job retry and queue monitor, false color composite previews, project/AOI deletion, chat export download, and Cesium Ion runtime configuration cleanly.
