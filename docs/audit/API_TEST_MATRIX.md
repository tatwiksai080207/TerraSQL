# TerraSQL 2.0 API Test Matrix

Complete inventory of HTTP endpoints enumerated from the live FastAPI OpenAPI schema (`openapi_inventory.json`: `62` OpenAPI route paths / `73` path plus method operations). Security, authorization, validation, and functional integration results were verified via `run_api_security_audit.py` (`37/37 passed, 0 failed`), `pytest tests/ -v` (`65/65 passed, 0 failed`), and live browser execution (`browser_audit_prod_after.json`, `browser_audit_dev_after.json`).

## Authentication and Session Management

| Method | Path | Verification Evidence |
| :--- | :--- | :--- |
| `POST` | `/api/v2/auth/register` | Verified `201`, bcrypt hashing, default project creation, password validation |
| `POST` | `/api/v2/auth/login` | Verified `200` with JWT bearer issue; invalid password rejected (`401`) |
| `GET` | `/api/v2/auth/me` | Verified `200` authenticated user metadata without exposing password hash |
| `PATCH` | `/api/v2/auth/settings` | Verified user settings update scoped strictly to caller identity |

## Projects, Workspaces, Saved Queries, and Annotations

| Method | Path | Verification Evidence |
| :--- | :--- | :--- |
| `GET` | `/api/v2/projects` | Verified caller scoped project listing (`200`, cross tenant hidden) |
| `POST` | `/api/v2/projects` | Verified `201` private workspace creation; anon rejected (`401`) |
| `GET` | `/api/v2/projects/{project_id}` | Verified `200` for owner/viewer; `403` for unrelated user `U2` |
| `PATCH` | `/api/v2/projects/{project_id}` | Verified workspace state update requires `editor`/`owner` permission |
| `DELETE` | `/api/v2/projects/{project_id}` | Verified owner deletion cleans disk AOI folders & DB cascade; protects `proj_terrasql_demo` |
| `POST` | `/api/v2/projects/{project_id}/members` | Verified owner collaborator grant (`username` exact match, generic 404 prevents email enumeration) |
| `GET` | `/api/v2/projects/{project_id}/activity` | Verified audit log stream scoped to permitted project |
| `GET` | `/api/v2/saved-queries` | Verified saved spatial queries listing (`test_phase14`) |
| `POST` | `/api/v2/saved-queries` | Verified authenticated creation (`201`) |
| `DELETE` | `/api/v2/saved-queries/{query_id}` | Verified creator cleanup (`200`) |
| `GET` | `/api/v2/annotations` | Verified AOI scoped annotation listing (`test_phase14`) |
| `POST` | `/api/v2/annotations` | Verified `403` for non editor on demo project; `201` on owned project |
| `DELETE` | `/api/v2/annotations/{ann_id}` | Verified deletion cleanup (`test_phase14`) |

## Global AOIs, Geocoding, Uploads, and STAC Catalog

| Method | Path | Verification Evidence |
| :--- | :--- | :--- |
| `GET` | `/api/v2/geocode` | Verified coordinate parsing and live Nominatim Santiago search (`200`) |
| `POST` | `/api/v2/aois/stac/search` | Verified live Planetary Computer search (`1069` scenes for Santiago bbox) |
| `POST` | `/api/v2/aois` | Verified bbox quota rejection (`400`), async ingestion dispatch, Southern Hemisphere UTM `EPSG:32719` |
| `GET` | `/api/v2/aois/{aoi_id}/status` | Verified `200` for permitted AOI; `403` cross tenant for user `U2` |
| `DELETE` | `/api/v2/aois/{aoi_id}` | Verified clean AOI deletion (`test_phase9`) |
| `POST` | `/api/v2/aois/{aoi_id}/upload/geotiff` | Verified RGB/multispectral CRS check, upload quota (`400` corrupt), `200` ingest |
| `POST` | `/api/v2/aois/{aoi_id}/upload/vector` | Verified GeoJSON/Shapefile/KML/GPKG, Zip Slip (`400`), ZIP bomb byte cap (`400`) |

## Map Layers, Tiles, and Camera Bookmarks

| Method | Path | Verification Evidence |
| :--- | :--- | :--- |
| `GET` | `/api/v2/layers/{aoi_id}` | Verified built in + custom layer inventory; `403` cross tenant (`U2`) |
| `GET` | `/api/v2/layers/{aoi_id}/features` | Verified viewport bbox filter, pagination, `422` on malformed `bbox=abc,1,2,3` |
| `PATCH` | `/api/v2/layers/{layer_id}` | Verified visibility/opacity toggle persistence |
| `POST` | `/api/v2/layers/{layer_id}/duplicate` | Verified custom layer duplication (`test_phase8`/`test_phase12`) |
| `DELETE` | `/api/v2/layers/{layer_id}` | Verified custom layer removal (`test_phase8`/`test_phase12`) |
| `GET` | `/api/v2/tiles/{imagery_id}/metadata` | Verified `rio-tiler` bounds, zoom levels, and band inventory (`200`) |
| `GET` | `/api/v2/tiles/{imagery_id}/preview.png` | Verified `200` PNG overview; `422` on out of range `?bands=99` |
| `GET` | `/api/v2/tiles/{imagery_id}/{z}/{x}/{y}.png` | Verified valid PNG tile and transparent 256x256 PNG for OOB tiles |
| `GET` | `/api/v2/bookmarks` | Verified `200` AOI filtered bookmark listing |
| `POST` | `/api/v2/bookmarks` | Verified anon write blocked (`401`); authenticated `201` creation (`test_phase8`) |
| `DELETE` | `/api/v2/bookmarks/{bookmark_id}` | Verified owner deletion (`200`); cross user denied (`403`) |

## Vision Detection, Curation, and Background Jobs

| Method | Path | Verification Evidence |
| :--- | :--- | :--- |
| `POST` | `/api/v2/detection/run` | Verified async job enqueue, Redis GPU lock, sequential FP16 execution (`test_phase10`) |
| `POST` | `/api/v2/detection/batch` | Covered via batch endpoint schema and shared `dispatch_detection_job` path |
| `GET` | `/api/v2/detection/cache/{aoi_id}` | Verified `200` extraction cache log inspection |
| `DELETE` | `/api/v2/detection/cache/{aoi_id}` | Verified authenticated cache invalidation (`test_phase10`) |
| `GET` | `/api/v2/features/{aoi_id}` | Verified feature list with per object `gdino_score`, `remoteclip_prob`, `crop_path` |
| `POST` | `/api/v2/features/{aoi_id}` | Verified authenticated manual polygon creation (`test_phase10`) |
| `PATCH` | `/api/v2/features/{feature_id}` | Verified geometry/review status update (`test_phase10`) |
| `DELETE` | `/api/v2/features/{feature_id}` | Verified deletion cleanup (`test_phase10`) |
| `POST` | `/api/v2/features/{aoi_id}/deduplicate` | Verified spatial IoU deduplication inside AOI |
| `GET` | `/api/v2/crops/{aoi_id}/{filename}` | Verified crop image HTTP `200` and path traversal guard (`400`) |
| `GET` | `/api/v2/jobs` | Verified job listing (`200`) |
| `GET` | `/api/v2/jobs/{job_id}` | Verified durable status polling (`test_phase10`) |
| `POST` | `/api/v2/jobs/{job_id}/cancel` | Verified cancellation status (`step5` audit + `test_phase10`) |
| `POST` | `/api/v2/jobs/{job_id}/retry` | Covered by job store state transition and worker dispatch |
| `GET` | `/api/v2/jobs/{job_id}/stream` | SSE event endpoint registered in OpenAPI and job router |

## Conversational AI, Spatial Analysis, Imagery, Analytics, Exports, and Legacy V1

| Method | Path | Verification Evidence |
| :--- | :--- | :--- |
| `POST` | `/api/v2/chat` | Verified multi turn Groq context (`83` -> `77` tanks), confirmation gate (`409` AOI mismatch) |
| `POST` | `/api/v2/chat/stream` | Verified real SSE `token` + `result` stream (`test_phase11`) |
| `GET` | `/api/v2/conversations` | Verified `200` empty list when anonymous; scoped by user ID when signed in |
| `GET` | `/api/v2/conversations/{conversation_id}` | Verified `200` on active thread UUID (`test_phase11`); `403` on private user thread |
| `DELETE` | `/api/v2/conversations/{conversation_id}` | Verified clean deletion (`test_phase11`) |
| `GET` | `/api/v2/analysis/catalog` | Verified `200` vector and advanced tool catalog |
| `POST` | `/api/v2/analysis/run` | Verified `buffer`, `area`, `density`, DEM `slope`/`aspect`/`zonal`, `400` on missing params |
| `GET` | `/api/v2/imagery/{aoi_id}` | Verified `200` imagery asset inventory |
| `POST` | `/api/v2/imagery/{aoi_id}/fetch-scene` | Verified unauthenticated rejected (`401`); cross tenant rejected (`403`) |
| `POST` | `/api/v2/imagery/{imagery_id}/spectral-index` | Verified `NDVI = 0.60` calculation and RGB spectral block (`400`) (`test_phase13`) |
| `GET` | `/api/v2/imagery/{imagery_id}/composite.png` | Verified `200` false color IR PNG composite (`test_phase13`) |
| `POST` | `/api/v2/imagery/{aoi_id}/change-detection` | Verified `100%` vegetation loss computation (`test_phase13`) |
| `GET` | `/api/v2/imagery/artifacts/{aoi_id}/{filename}` | Verified raster artifact fetch with path sanitization |
| `GET` | `/api/v2/analytics/{aoi_id}` | Verified `200` live PostGIS distributions; `403` cross tenant (`U2`) |
| `GET` | `/api/v2/exports/{aoi_id}` | Verified all 7 export formats (`geojson`, `gpkg`, `shp.zip`, `kml`, `csv`, `xlsx`, `tif`) + `403` `U2` |
| `POST` | `/api/v2/reports/generate` | Verified real PDF (`%PDF`) & HTML generation + XML escaping (`test_audit_regressions`) |
| `GET` | `/api/v2/health`, `/health` | Verified `200` PostGIS, Redis, GRASS, GPU VRAM health reporting |
| `GET` | `/api/v2/system/config` | Verified `200` sanitized quota/model diagnostics without leaking API keys |
| `GET/POST` | `/api/aois`, `/api/aois/create`, `/api/query`, `/api/export/gpkg/{aoi_id}` | Verified v1 backwards compatibility endpoints (`test_phase5`, `browser_audit`) |
