# TerraSQL 2.0 Measured Performance and Resource Report

All figures below were measured directly during this audit on local workstation hardware (NVIDIA GeForce RTX 3050 Laptop GPU with `4095.5 MB` VRAM, Python `3.11.9`, PostgreSQL 16 + PostGIS 3.4.3, Redis, GRASS GIS `8.5.0`) and Chromium headless runs. Historical pre-existing research CSVs under `outputs/` and `data/kaggle_outputs/` were preserved untouched.

## 1. Computer Vision Pipeline (Uncached 640 x 640 Houston Crop, 4 Tiles)

Measured live via `docs/audit/evidence/run_ai_grass_gis_audit.py`:
- **Total Wall Clock Inference Time:** `33.783 s`
- **Hardware Execution Profile:** Sequential FP16 offloading (`GDINO -> SAM -> RemoteCLIP`)
  - Stage 1 (`GroundingDINORunner`, `IDEA-Research/grounding-dino-base`): `455 MB` base -> `1267 MB` forward peak -> `8 MB` after unload
  - Stage 2 (`SAMRunner`, `facebook/sam-vit-base`): `195 MB` load -> `1785 MB` peak -> `8 MB` after unload
  - Stage 3 (`RemoteCLIPScorer`, `ViT-L-14`): `834 MB` load -> dual crop scoring -> `8 MB` after unload
- **Overall GPU Peaks:** `1784.6 MB` CUDA allocated / `2386.0 MB` CUDA reserved (`58.3%` of `4095.5 MB` hardware VRAM limit).
- **Output Count:** `36` raw tile boxes -> `4` deduplicated storage tank polygons (`4/4` crops persisted).

## 2. Topology Cleaning Engine Comparison (Same 4-Tank Mask)

- **Raw Contour Extraction (`rasterio`):** `5` features, `1,153` vertices, `12,278.11 m^2`, `< 0.1 s`
- **Python Morphology (`PythonTopologyCleaner`):** `4` valid features, `101` vertices (`91.2%` vertex reduction), `12,264.43 m^2`, `< 0.1 s`
- **Headless GRASS GIS 8.5 (`grass85.bat`):** `4` valid features, `91` vertices (`92.1%` vertex reduction), `12,851.52 m^2`, `8.396 s`

## 3. Spatial SQL, LLM Routing, and Background Worker Latency

- **Live Spatial SQL Query (Chrome browser audit `dev_10_sql_attribute_drawer`):**
  - End to end browser round trip: `3,442 ms` (`76` tanks within 500 m of waterways)
  - Groq LLM SQL planning/generation: `1,355 ms`
  - PostGIS read-only UTM execution (`terrasql_reader`): `18.8 ms`
- **Standalone Celery Worker (`celery -P solo` on Windows):** `0.281 s` task turn around for `src.workers.tasks.run_aoi_ingestion_task`.
- **PostgreSQL Full Test Suite (`65` tests in `tests/`):** `159.04 s` total (including live GPU sequential pass, GRASS subprocesses, Sentinel-2/NAIP raster I/O, and multi-format export verification).

## 4. Frontend Load and Rendering Performance

- **Vite Dev Mode (`http://127.0.0.1:5173`, cold on-demand Cesium pre-bundling before first warm cache):** `25,279 ms` DOM loaded / `29,283 ms` first usable (`browser_audit_dev.json`); warmed dev reload (`dev_after`): `5,069 ms` DOM loaded / `9,084 ms` first usable.
- **Production Bundle Preview (`http://127.0.0.1:4173`, `dist/`):** `2,208 ms` DOM loaded / `6,225 ms` first usable (`browser_audit_prod_after.json`), `0` WebGL errors, `1255 x 1000` active globe canvas.
- **Vite Production Build Artifacts (`tsc -b && vite build`):** `3.58 s` bundle build; note `WorkspacePage` chunk is `4,322.87 kB` (`1,157.32 kB` gzip) largely due to CesiumJS dependencies, warranting optional future code splitting if sub second mobile TTI becomes a deployment target.
