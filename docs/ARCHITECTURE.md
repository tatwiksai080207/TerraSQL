# TerraSQL 2.0 Target System Architecture

## 1. High Level Overview

TerraSQL 2.0 upgrades TerraSQL into a full stack geospatial intelligence platform while preserving its zero compromise scientific vision pipeline, dual topology cleaners, and AST guarded spatial SQL architecture.

```text
+-----------------------------------------------------------------------------+
|                 REACT 19 + TYPESCRIPT + CESIUMJS 1.148 FRONTEND             |
|  - Interactive 2D/2.5D/3D Earth Globe (CesiumJS) with WebGL Fallback        |
|  - Top Workspace & Command Bar (Ctrl+K, Place Search, Scene Mode, Auth)     |
|  - Left Collapsible Rail (Layers, Detect AI, Analysis, Imagery, Exports)    |
|  - Right Terra AI Assistant (Streaming Multi Turn Copilot & Quick SQL)      |
|  - Bottom Collapsible Drawer (Searchable Attribute Table, SQL Telemetry)    |
+--------------------------------------+--------------------------------------+
                                       | HTTP / REST / SSE
                                       v
+-----------------------------------------------------------------------------+
|                       FASTAPI APPLICATION SERVER (v1 + v2)                  |
|  - Auth & RBAC Middleware (JWT + Bcrypt, Owner / Editor / Viewer Roles)     |
|  - Versioned REST Routers (/api/v2/*, 62 OpenAPI paths)                     |
|  - Raster Tile Service (/api/v2/tiles via rio-tiler XYZ + Composites)       |
|  - Server Sent Events (/api/v2/jobs/{id}/events & /api/v2/chat/stream)      |
|  - 16 Typed GIS Tools + Strengthened SQLGuard AST & Read Only Firewall      |
+-------------------+--------------------------------------+------------------+
                    |                                      |
          Redis Broker & PubSub                  SQLAlchemy + Alembic
          Distributed GPU Mutex                  (0001 -> 0003 Applied)
                    v                                      v
+-----------------------------------+   +-------------------------------------+
|        BACKGROUND WORKERS         |   |    POSTGRESQL 16 + POSTGIS 3.4      |
|  - CPU Queue: OSM, STAC, Topology |   |  - Metric UTM + WGS84 Spatial Data  |
|    GRASS GIS 8, Spatial Analysis, |   |  - Users, Projects, Project Members |
|    Exports & PDF/HTML Reports     |   |  - Imagery Assets, Custom GIS Layers|
|  - GPU Queue (concurrency=1):     |   |  - Jobs, Conversations, Messages    |
|    GroundingDINO + SAM +          |   |  - Bookmarks, Saved Queries, Notes  |
|    RemoteCLIP Sequential FP16     |   |  - Security Audit Logs              |
+-----------------------------------+   +-------------------------------------+
```

## 2. Backend Module Layout

```text
src/
├── config.py                # Pydantic settings (DB, Redis, LLM, portable GRASS auto detect, limits)
├── auth/                    # Password hashing (bcrypt), JWT issue/verify, RBAC project dependencies
├── ingestion/               # Geocoding, STAC search, CRS/UTM helpers, OSMnx loader, upload validators
├── vision/                  # GroundingDINO, SAM, RemoteCLIP, tiled inference + per instance matching
├── topology/                # Python morph cleaner, portable GRASS GIS 8 cleaner, PostGIS ingestor
├── imagery/                 # rio-tiler XYZ tile server, band inspection, guarded NDVI/NDWI/NDBI & delta
├── spatial/                 # PostGIS UTM vector analysis, networkx routing, zonal stats, DEM terrain
├── agent/                   # Query planner, SQL generator, SQLGuard AST firewall, 16 Terra AI tools
├── services/                # Multi format exporters (7 formats) and ReportLab PDF/HTML generator
├── workers/                 # Celery app, Redis/file GPU mutex, CPU & GPU tasks, durable job store
└── api/
    ├── main.py              # FastAPI app assembly, CORS, rate limiting, crop route, v1+v2 routers
    ├── deps.py              # SlowAPI limiter, secret redaction, audit logging helpers
    ├── v1_compat.py         # Backwards compatible v1 routes (/health, /api/aois, /api/query)
    └── v2/                  # Modular versioned routers across all platform capabilities
```

## 3. Dual Mode Execution and Low VRAM Protection

- **RTX 3050 4 GB GPU Safety:** All vision inference runs behind a distributed GPU lock (`Redis` with local file mutex fallback) and single GPU worker concurrency (`--concurrency=1`). Sequential FP16 execution (`GroundingDINO -> free_vram() -> SAM -> free_vram() -> RemoteCLIP -> free_vram()`) keeps observed peak VRAM around `1.78 GB` on local runs.
- **Flexible Deployment Topology:** Production deployments use Redis + dedicated CPU/GPU Celery workers (`WORKER_MODE=celery` via Docker Compose `fullstack` profile), while single machine Windows development supports either Celery solo pool workers (`celery -P solo`) or the in process bounded thread worker (`WORKER_MODE=embedded`) backed by durable PostgreSQL `jobs` rows.

## 4. Security Architecture

1. Natural language SQL queries run exclusively under the restricted `terrasql_reader` PostgreSQL role after passing `sqlglot` AST verification (table allowlists, multi statement rejection, comment stripping detection, mandatory `aoi_id` scoping, query timeout, and row limit caps).
2. Read/write access on `users`, `projects`, `project_members`, `conversations`, `messages`, `audit_logs`, and private AOIs is strictly denied to `terrasql_reader` (verified via migration `0002_lockdown_reader_privileges.py`) and gated by JWT + backend RBAC dependencies.
3. Uploaded GeoTIFF, GeoJSON, KML, zipped Shapefile, and GeoPackage archives undergo extension validation, zip slip path traversal inspection, size caps, and CRS validation.
