# TerraSQL API Reference

This document summarizes the preserved TerraSQL v1 compatibility routes and the versioned TerraSQL 2.0 `/api/v2` REST and streaming endpoints (62 documented OpenAPI paths). Full interactive schemas are exposed at `/docs` and exported cleanly to `frontend/openapi.json`.

## Preserved v1 Compatibility Endpoints

- `GET /health`: Service health and database connectivity check.
- `GET /api/aois`: Lists accessible study areas with UTM zone, GSD resolution, GeoJSON footprint, and feature counts.
- `POST /api/aois/create` registers an AOI boundary and requires editor access to the destination project. Duplicate identifiers return HTTP 409 on both AOI creation endpoints.
- `POST /api/query`: Runs natural language spatial planning, SQLGuard validation, PostGIS read only execution, and association mining.
- `GET /api/export/gpkg/{aoi_id}`: Packages core AOI and OSM/VLM layers into an OGC GeoPackage file.

## TerraSQL 2.0 `/api/v2` Platform Routers

- **System Health & Config (`/api/v2/health`, `/api/v2/config`):** Inspects PostgreSQL admin and read only role connectivity, Redis status, GPU VRAM telemetry, GRASS GIS 8 binary availability, and runtime limits without exposing secrets.
- **Authentication (`/api/v2/auth`):** `POST /register`, `POST /login`, `GET /me`, `PATCH /me` using JWT tokens and bcrypt password hashing.
- **Projects & Activity (`/api/v2/projects`):** Workspace creation, workspace state snapshot persistence (`PATCH /{project_id}`), collaborator invitations (`viewer`/`editor`), and audit log history (`GET /{project_id}/activity`).
- **Global AOIs, Geocoding, STAC & Uploads (`/api/v2/geocode`, `/api/v2/aois`):** Place and coordinate lookup, Planetary Computer STAC scene discovery, asynchronous global AOI registration (`POST /api/v2/aois`), status tracking (`GET /api/v2/aois/{aoi_id}/status`), and validated GeoTIFF / GeoJSON / KML / zipped Shapefile / GeoPackage uploads.
- **Imagery, Tiles & Remote Sensing (`/api/v2/tiles`, `/api/v2/imagery`):** Dynamic `rio-tiler` XYZ raster tile streaming, PNG previews, band metadata inspection, STAC historical scene acquisition, spectral indices (`NDVI`, `NDWI`, `NDBI`) strictly guarded against optical RGB misuse, false color composites, and CRS aligned change detection.
- **Layers, Curation & Bookmarks (`/api/v2/layers`, `/api/v2/features`, `/api/v2/bookmarks`, `/api/v2/crops`):** Viewport filtered and paginated GeoJSON feature streaming, layer style/visibility persistence, layer duplication/deletion, per object confidence inspection, manual geometry editing, review status updates, duplicate removal, crop thumbnails, and 3D camera bookmarks.
- **AI Detection & Background Jobs (`/api/v2/detection`, `/api/v2/jobs`)** supports multiclass dispatch, batch inference, cache lookup and invalidation, job polling, and a live stream at `GET /api/v2/jobs/{job_id}/stream`. Dispatch and cancellation require editor access to every affected AOI. Failed or cancelled ingestion and detection jobs can be retried. Send access tokens in the `Authorization: Bearer …` header.
- **Terra AI Assistant (`/api/v2/conversations`, `/api/v2/chat`):** Persistent PostgreSQL conversation threads, streaming SSE chat turns (`/api/v2/chat/stream`), confirmation gating before expensive actions, and 16 allowlisted validated GIS tools.
- **Spatial Analysis Tools (`/api/v2/analysis/run`)** supports UTM PostGIS vector tools, road routing and service areas, zonal statistics, and suitability grids. Slope, aspect, viewshed, and line of sight use a single-band DEM registered to the AOI.
- **Analytics, Saved Items, Exports & Reports (`/api/v2/analytics`, `/api/v2/saved-queries`, `/api/v2/annotations`, `/api/v2/exports`, `/api/v2/reports/generate`):** Real PostGIS metrics and scatter data, saved queries, spatial annotations, seven downloadable dataset formats (`GeoJSON`, `GeoPackage`, zipped `Shapefile`, `KML`, `CSV`, `Excel`, `GeoTIFF`), and PDF/HTML scientific reports.
