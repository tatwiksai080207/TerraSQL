# TerraSQL 2.0: Open Vocabulary GeoAI Platform and Automated Spatial SQL Intelligence

TerraSQL 2.0 is a full stack geospatial intelligence platform coupling high resolution aerial remote sensing imagery, open vocabulary vision foundation models, dual engine topological vector cleaning, and neuro symbolic conversational spatial analysis in PostgreSQL PostGIS. It preserves every verified scientific pipeline and benchmark result from TerraSQL 1.0 inside a modern React, TypeScript, CesiumJS, and FastAPI architecture.

The platform resolves three core challenges in operational remote sensing and GIS:
1. Closed vocabulary aerial detectors fail to generalize cleanly to arbitrary infrastructure targets without expensive retraining. TerraSQL fuses **GroundingDINO base**, **SAM vit base**, and **RemoteCLIP ViT L 14** in sequential FP16 execution tailored to consumer 4 GB GPUs.
2. Direct polygonization of raw neural segmentation masks yields self intersecting polygons and thousands of sliver artifacts that distort spatial joins. TerraSQL provides both headless **GRASS GIS 8** (`r.neighbors`, `r.to.vect`, `v.clean`, `v.generalize`) and **Python morphological cleaning**, plus scientific ablation across both engines.
3. Unconstrained LLM SQL generation creates SQL injection, CRS mismatch, and destructive mutation risks. TerraSQL pairs AST verified **SQLGuard** and restricted `terrasql_reader` PostgreSQL roles with typed PostGIS analytical tools and JWT/RBAC multi project ownership.

---

## System Architecture

```mermaid
graph TD
    User["React 19 + TypeScript + CesiumJS 3D Globe Workspace"] --> API["FastAPI Versioned REST and SSE API (/api/v2/*)"]
    API --> Auth["JWT Auth and Backend Project RBAC"]
    API --> Tools["16 Validated Terra AI Tools + Confirmation Gate"]
    Tools --> SQLGen["Schema Aware SQL Generator + SQLGuard AST"]
    SQLGen --> PGReadOnly[("PostgreSQL 16 + PostGIS 3.4 (terrasql_reader)")]

    API --> Workers["Redis Broker + Celery / Embedded Workers + GPU Mutex"]
    Workers --> Ingestion["Global Geocoder + Planetary Computer STAC + OSMnx + Upload Validator"]
    Workers --> Vision["Sequential FP16 Vision Engine: GroundingDINO -> SAM -> RemoteCLIP"]
    Vision --> Cleaner{"Topology Engine"}
    Cleaner -->|GRASS GIS 8| GRASS["r.neighbors -> r.to.vect -> v.clean -> v.generalize"]
    Cleaner -->|Fallback| PyMorph["SciPy Morphology + Shapely Simplification"]
    GRASS --> PGAdmin[("PostGIS UTM + WGS84 Storage & GIST Indexes")]
    PyMorph --> PGAdmin

    PGAdmin --> Tiles["rio-tiler XYZ Raster Tiles & Spectral Composites"]
    PGAdmin --> Analysis["PostGIS UTM Vector Analysis, Routing & DEM Terrain"]
    PGAdmin --> Exports["GeoJSON, GeoPackage, Shapefile, KML, CSV, Excel, GeoTIFF & PDF Reports"]
```

Detailed system and API documentation is maintained in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/API_REFERENCE.md](docs/API_REFERENCE.md), [docs/PROJECT_AUDIT.md](docs/PROJECT_AUDIT.md), and [docs/PROGRESS.md](docs/PROGRESS.md).

---

## Platform Capabilities in TerraSQL 2.0

### 1. Interactive 2D and 3D Globe Workspace (`frontend/`)
- **CesiumJS 1.148 Globe Engine:** Smooth transitions across 3D Globe, 2.5D Columbus View, and 2D Map scene modes with terrain elevation toggling, vertical exaggeration, compass reset, camera bookmarks, fullscreen control, and coordinate/altitude readouts.
- **Interactive GIS Tools:** Polyline distance measurement, polygon area and perimeter measurement, elevation profile sampling, global coordinate/place search via Nominatim, interactive rectangle/circle/polygon AOI drawing, and feature clicking inspection popups.
- **Explicit Scientific Provenance:** Building extrusions in 3D mode are explicitly flagged as visual estimates when measured heights are absent (`is_height_measured: false`), rather than misrepresenting synthetic geometry as LiDAR survey heights.

### 2. Zero Compromise Sequential FP16 Vision Engine (`src/vision/`)
- Executes full flagship weights (`IDEA-Research/grounding-dino-base`, `facebook/sam-vit-base`, `chendelong/RemoteCLIP` ViT L 14) with sequential GPU loading and explicit CUDA cache clearing (`free_vram()`), maintaining observed peak VRAM around `1.78 GB` on a 4 GB NVIDIA GeForce RTX 3050 Laptop GPU.
- Preserves per object GroundingDINO detection scores, SAM mask IoU, RemoteCLIP dual crop probabilities, fused scores, and bounding box crop thumbnails across manual polygon review, editing, deduplication, and cache invalidation workflows.

### 3. Global AOI Ingestion, Historical Imagery, and Remote Sensing (`src/ingestion/`, `src/imagery/`)
- Asynchronous global AOI registration searches **Microsoft Planetary Computer STAC** (NAIP, Sentinel 2 L2A), ingests OpenStreetMap layers (`osm_waterways`, `osm_roads`, `osm_buildings`), validates GeoTIFF/GeoJSON/KML/zipped Shapefile/GeoPackage uploads against zip slip traversal, automatically assigns metric UTM zones (`get_utm_epsg`), and serves dynamic XYZ map tiles via `rio-tiler`.
- **Spectral Integrity Guards:** Strictly blocks scientific multispectral index computation (`NDVI`, `NDWI`, `NDBI`) on 3 band optical RGB imagery and aligns multi date scenes via `rasterio.warp.reproject` before computing vegetation, water, and built area change deltas.

### 4. Spatial Analysis, Conversational Terra AI, and Reporting (`src/spatial/`, `src/agent/`, `src/services/`)
- **Terra AI Assistant:** Multi turn persistent conversations backed by PostgreSQL, Server Sent Events streaming responses, SQL inspection, highlight/fly to globe bindings, and 16 allowlisted validated GIS tools with confirmation gating before GPU detection or AOI creation.
- **Spatial Analysis Suite:** Metric UTM PostGIS vector tools (`buffer`, `intersection`, `union`, `difference`, `clip`, `dissolve`, `spatial_join`, topological predicates, `nearest_neighbor`, `clustering`), `networkx` road network shortest paths and service areas, zonal statistics, suitability grids, and DEM prerequisite checked terrain tools (`terrain_slope`, `terrain_aspect`, `viewshed`, `line_of_sight`).
- **Analytics and Exports:** Interactive Apache ECharts scatter cross filtering with the globe, sortable searchable attribute tables, workspace snapshot persistence, saved queries, spatial annotations, seven downloadable export formats (`GeoJSON`, `GeoPackage`, zipped `Shapefile`, `KML`, `CSV`, `Excel`, `GeoTIFF`), and ReportLab PDF/HTML scientific reports.

---

## Research Questions and Verified Benchmark Results

All TerraSQL 1.0 scientific experiments and historical Kaggle GPU outputs remain intact and unmodified.

### Research Question 1: Open Vocabulary Vision Ablation (LoveDA and DIOR)

The evaluation harness [kaggle/kaggle_rq1_benchmark.py](kaggle/kaggle_rq1_benchmark.py) benchmarks sliding window RemoteCLIP (`remoteclip_sliding`), GroundingDINO + SAM (`gdino_sam`), and RemoteCLIP dual crop aerial reranking (`terrasql_hybrid`) across **LoveDA (0.3 m)** urban/rural validation scenes and **DIOR** storage tank optical satellite scenes.

| Dataset | Vision Mode | Mean IoU | Precision | Recall | F1 Score | Inference Latency | Peak VRAM |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **LoveDA (0.3m)** | `remoteclip_sliding` | 0.1774 | 0.3502 | 0.2649 | 0.2572 | 3104.7 ms | 4.31 GB |
| **LoveDA (0.3m)** | `gdino_sam` | 0.3693 | 0.4062 | 0.9200 | 0.5203 | 1075.7 ms | 4.31 GB |
| **LoveDA (0.3m)** | **`terrasql_hybrid` (Ours)** | **0.3881** | **0.4834** | **0.7288** | **0.5299** | 1522.2 ms | 4.31 GB |
| **DIOR (Storage Tanks)** | `remoteclip_sliding` | 0.2883 | 0.4533 | 0.4245 | 0.3944 | 2044.1 ms | 7.33 GB |
| **DIOR (Storage Tanks)** | `gdino_sam` | 0.3409 | 0.4118 | 0.5836 | 0.4415 | 570.0 ms | 7.33 GB |
| **DIOR (Storage Tanks)** | **`terrasql_hybrid` (Ours)** | **0.3776** | **0.4633** | **0.5189** | **0.4526** | 710.1 ms | 7.33 GB |

![RQ1 Mean IoU Ablation](outputs/rq1_miou_ablation.png)

![RQ1 Qualitative Segmentation Grid](outputs/rq1_qualitative_grid.png)

Source records: [outputs/rq1_vision_benchmarks.csv](outputs/rq1_vision_benchmarks.csv) and [kaggle/KAGGLE_RUN_INSTRUCTIONS.md](kaggle/KAGGLE_RUN_INSTRUCTIONS.md).

### Research Question 2: Topological Simplification and PostGIS Query Latency

| Dataset Regime | Cleaning Regime | Feature Count | Geometric Validity | Total Vertices | Vertex Reduction | Slivers (<15 m²) | Slivers Removed | Seq Scan Latency | GIST Index Latency | Index Speedup |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Real AOI (Houston Tanks)** | **Raw Baseline** | 1 | 100.0% | 257 | 0.00% | 0 | 0.00% | 3.55 ms | 0.28 ms | **12.65x** |
| **Real AOI (Houston Tanks)** | **Python Morphology** | 1 | 100.0% | 20 | **92.22%** | 0 | 100.00% | 0.46 ms | 0.20 ms | **2.33x** |
| **Real AOI (Houston Tanks)** | **GRASS GIS 8 Cleaner** | 1 | 100.0% | 18 | **93.00%** | 0 | 100.00% | 0.39 ms | 0.18 ms | **2.23x** |
| **Synthetic Noise Stress Test** | **Raw Baseline** | 3300 | 100.0% | 19,828 | 0.00% | 3277 | 0.00% | 578.43 ms | 0.32 ms | **1796.35x** |
| **Synthetic Noise Stress Test** | **Python Morphology** | 23 | 100.0% | 267 | **98.65%** | 0 | **100.00%** | 3.89 ms | 0.25 ms | **15.63x** |
| **Synthetic Noise Stress Test** | **GRASS GIS 8 Cleaner** | 34 | 100.0% | 502 | **97.47%** | 4 | **99.88%** | 7.42 ms | 0.38 ms | **19.43x** |

![RQ2 Topology Simplification and PostGIS Query Latency](outputs/rq2_topology_latency.png)

Source records: [outputs/rq2_topology_latency.csv](outputs/rq2_topology_latency.csv).

### Research Question 3: Neuro Symbolic Text to PostGIS Synthesis and AST Defense

| Benchmark Dimension | Measured Result | Evaluation Description |
| :--- | :---: | :--- |
| **Legitimate Spatial Query Accuracy** | **100.0% (20/20)** | Natural language queries compiled into executable PostGIS SQL |
| **SQLGuard AST Security Rejection Rate** | **100.0% (10/10)** | Destructive DDL/DML, comment masks, stacked SQL, `pg_catalog`, and `geom_4326` metric attacks blocked |
| **Average LLM Synthesis Latency** | **3450.8 ms** | Planning, schema prompt generation, and AST validation |
| **Average PostGIS Query Execution Latency** | **9.2 ms** | GIST indexed spatial joins and scalar/tabular aggregations |
| **Average Total System Latency** | **8754.1 ms** | Complete query orchestration including rule mining |

![RQ3 Neuro Symbolic Text to PostGIS Accuracy and Defense](outputs/rq3_sql_accuracy.png)

Source records: [outputs/rq3_text2sql_results.csv](outputs/rq3_text2sql_results.csv).

---

## Hardware and Verified Software Environment

- **Operating System:** Windows 11 AMD64 (with Linux Docker deployment support)
- **Processor & RAM:** AMD Ryzen 7 (16 logical cores), 15.26 GB System RAM
- **Local GPU:** NVIDIA GeForce RTX 3050 Laptop GPU (4095.5 MB VRAM, PyTorch `2.6.0+cu124`)
- **Database & Cache:** Docker PostgreSQL 16 + PostGIS `3.4.3` (Alembic revision `0003_sync_cache_imagery_ids`), Redis 7 Alpine
- **GIS Software:** OSGeo4W GRASS GIS `8.5` (auto detected cleanly without hardcoded path dependency)
- **Runtimes:** Python `3.11.9` (`.venv`), Node.js `v24.19.0`, React `19.3.1`, TypeScript `5.8.3`, CesiumJS `1.148.1`, Vite `8.4.2`

---

## Setup, Installation, and Running TerraSQL 2.0

### 1. Environment Variables and External Credentials
Copy `.env.example` to `.env` (never overwrite existing secrets) and populate:
- `LLM_API_KEY` configures an OpenAI-compatible provider. Without a configured provider, TerraSQL can answer basic feature counts from PostGIS. For local Ollama, set `LLM_PROVIDER=ollama` and point `LLM_BASE_URL` to its OpenAI-compatible endpoint.
- `JWT_SECRET_KEY` is a shared random signing key of at least 32 bytes. Without a valid configured key, the server generates a process-local key and sessions expire on restart. Set a shared key before running multiple API processes.
- `VITE_CESIUM_ION_TOKEN` (optional): Required only if enabling Cesium World Terrain elevation sampling or Google Photorealistic 3D Tiles. Without it, the workspace operates cleanly using Ellipsoid terrain and Esri / OpenStreetMap / CARTO basemaps. You can also test a client token at runtime via the **Settings** page without rebuilding Docker assets.

### 2. Local Setup on Windows
1. Start PostGIS and Redis infrastructure:
   ```powershell
   docker compose up -d postgis redis
   ```
2. Create or activate `.venv`, install Python dependencies, and run Alembic migrations:
   ```powershell
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   .venv\Scripts\python.exe -m alembic upgrade head
   .venv\Scripts\python.exe scripts\validate_env.py
   ```
3. Install frontend dependencies and start the complete development workspace:
   ```powershell
   cd frontend
   npm install
   cd ..
   .\scripts\start_dev.ps1
   ```
   Or launch manually in two terminals:
   - Terminal 1 (Backend API): `.venv\Scripts\uvicorn.exe src.api.main:app --host 127.0.0.1 --port 8000 --reload`
   - Terminal 2 (Frontend Vite): `cd frontend; npm run dev`
   Open `http://localhost:5173` for the React 3D workspace or `http://127.0.0.1:8000/docs` for Swagger API docs.

### 3. Linux Development and Full Stack Docker Deployment
- **Linux Local Development:** Run `./scripts/start_dev.sh` after creating `.venv` and running `npm install` in `frontend/`.
- **Docker Full Stack (`postgis`, `redis`, `api`, `worker_cpu`, `worker_gpu`, `frontend`):**
  ```bash
  docker compose --profile fullstack up --build -d
  ```
  (Note: `worker_gpu` requires NVIDIA Container Toolkit on Linux hosts; CPU queues and PostGIS/API run without GPU passthrough.)

### 4. Verification Commands
Run all automated backend, frontend, and live Chrome E2E verification checks:
```powershell
.venv\Scripts\python.exe -m pytest tests/ -v
cd frontend
npm test
npm run build
npx playwright test --reporter=list
```

---

## Known Limitations
- **4 GB VRAM Model Sequential Execution:** Simultaneous concurrent GPU detection jobs are serialized by the Redis/file GPU lock to prevent out of memory crashes on 4 GB cards; CPU fallback inference works for diagnostics but runs significantly slower than CUDA.
- **Spectral Indices and 3D Heights:** Optical 3 band GeoTIFF rasters (e.g. NAIP RGB or TMS extracts) cannot compute scientific NDVI/NDWI/NDBI indices, and 3D building extrusions without `height_m` attributes represent estimated visual heights rather than measured survey elevations.
- **Terrain Analysis Prerequisite:** `terrain_slope`, `terrain_aspect`, `viewshed`, and `line_of_sight` require an explicitly tagged elevation DEM raster rather than optical RGB imagery.
- **Optional Cloud Providers:** Geocoding (`nominatim.openstreetmap.org`) and STAC catalog queries (`planetarycomputer.microsoft.com`) require internet access; coordinate search works offline.

---

## Academic References

1. Liu, F., et al. (2024). RemoteCLIP: A Vision Language Foundation Model for Remote Sensing. *IEEE Transactions on Geoscience and Remote Sensing*, 62, pp. 1 to 16.
2. Dutta, S., et al. (2025). AerOSeg: Open Vocabulary Aerial Segmentation via Dual Crop Visual Language Alignment. *IEEE/CVF CVPRW (EarthVision)*.
3. Wang, J., et al. (2021). LoveDA: A Benchmark Dataset for Remote Sensing Land Cover Mapping. *NeurIPS Datasets and Benchmarks*.
4. Li, K., et al. (2020). Object Detection in Optical Remote Sensing Images: A Survey and a New Benchmark (DIOR). *ISPRS Journal of Photogrammetry and Remote Sensing*, 159, pp. 296 to 307.
5. OSGeo Development Team. (2024). Geographic Resources Analysis Support System (GRASS GIS) Software, Version 8. Open Source Geospatial Foundation.
