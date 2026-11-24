# TerraSQL: Master Engineering Blueprint & Agent Implementation Guide

**Project Full Title:** Open-Vocabulary Vision-Language Segmentation and Automated Spatial Querying in PostGIS  
**Short Project Name:** `TerraSQL`  
**Course Context:** DAS 703 — Introduction to GIS  
**Team Members:** Molleti Tatwik Sai (BT2024200), Boyina Saketh (BT2024085), Kadire Yalla Sreenivas Yaswanth (BT2024087), Jakkampudi Sathvik (IMT2023124)

---

## 0. Mandatory Agent Operating Protocol & Phase-Gate State Machine

**READ THIS ENTIRE DOCUMENT BEFORE WRITING ANY CODE OR RUNNING ANY COMMAND.**

You are acting as a disciplined GeoAI engineering agent implementing **TerraSQL** for a student with a **local Ryzen 7 + 16 GB RAM + NVIDIA RTX 3050 (4 GB VRAM)** workstation and **free Kaggle GPU Notebooks (T4 16 GB / P100 16 GB)** for compute-heavy batch runs.

### 0.1 Core Execution Rules (Non-Negotiable)
1. **Zero Quality Compromise:** NEVER downgrade flagship models (`IDEA-Research/grounding-dino-base`, `facebook/sam-vit-base`, `RemoteCLIP-ViT-L-14`) to weaker `tiny` or `ViT-B-32` variants. Instead, use the **Hybrid Compute Strategy (Section 2)**:
   - Locally on RTX 3050 (4 GB VRAM): Run flagship models via **Sequential Stage-Wise FP16 VRAM Offloading** (only ONE model on GPU at a time; peak VRAM $< 2.8\text{ GB}$).
   - On Kaggle Free GPU (T4/P100 16 GB): Offload heavy multi-image benchmark sweeps (`LoveDA` + `DIOR` in Phase 6) and optional large-AOI batch extractions using self-contained Kaggle scripts.
2. **Strict Phase-Gate Enforcement via `.terrasql_state.json`:**
   - Maintain a persistent state file `.terrasql_state.json` at the repo root (git-ignored or tracked cleanly; keep tracked so progress is versioned, never put secrets inside it).
   - **BEFORE starting any new phase**, you MUST read `.terrasql_state.json` AND verify on the actual filesystem/environment that **every item in `pending_manual_actions` and `required_external_artifacts` from the previous step is actually completed**.
   - **IF ANY PREVIOUS MANUAL ACTION OR REQUIRED FILE IS MISSING:** **STOP IMMEDIATELY.** Do **NOT** write code for the next phase. Clearly tell the user which exact prerequisites are still missing, provide step-by-step instructions to complete them, and wait.
3. **One Phase Per Invocation:** Execute strictly ONE phase per user trigger (Prompt 2), run the complete automated test suite for that phase, verify 100% pass rate, commit all clean code to Git, update `.terrasql_state.json`, and present a clear **Manual Handoff Checklist** (if any manual action or Kaggle run is required before the next phase).
4. **No Fake Data or Mocked Metrics:** Every benchmark metric, GeoJSON polygon, and `EXPLAIN ANALYZE` timing MUST come from real execution on real data.
5. **Use Reference Code Verbatim:** Use the exact API patterns in Section 8 for `SequentialVRAMManager`, `RemoteCLIP`, `GroundingDINO`, `SAM`, `OSMnx 2.x`, `GRASS GIS 8`, and `sqlglot`.

### 0.2 Schema for `.terrasql_state.json`
The agent creates this file during Setup (Prompt 1) and updates it at the end of every phase:

```json
{
  "pc_specs": {
    "os": "detected_at_setup",
    "cpu": "detected_at_setup",
    "ram_gb": 0,
    "gpu_name": "detected_at_setup",
    "gpu_vram_gb": 0,
    "cuda_available": false,
    "python_version": "detected_at_setup",
    "docker_available": false,
    "grass_available": false,
    "git_available": false,
    "free_disk_gb": 0
  },
  "current_completed_phase": -1,
  "next_phase": 0,
  "status": "AWAITING_USER_SETUP",
  "pending_manual_actions": [
    {
      "id": "env_llm_key",
      "description": "Add valid LLM_API_KEY to .env",
      "verification_rule": ".env exists and LLM_API_KEY is not placeholder"
    }
  ],
  "required_external_artifacts": [],
  "phase_history": []
}
```

---

## 1. Strategic Upgrades Over the Initial Proposal

The initial 1-page proposal had 5 technical bottlenecks that would break in production. This blueprint fixes all 5 without compromising academic rigor:

| # | Bottleneck in Initial Proposal | Upgrade Implemented in TerraSQL | Recruiter & Academic Payoff |
|---|---|---|---|
| **1** | Vanilla `RemoteCLIP` outputs image-level embeddings, not pixel-accurate polygons. | **Hybrid 3-Mode Open-Vocabulary Pipeline (`TerraSQL-OV`)**: Couples `IDEA-Research/grounding-dino-base` + `facebook/sam-vit-base` + **`RemoteCLIP-ViT-L-14` dual-crop aerial reranking** (inspired by *AerOSeg*, CVPRW 2025) with **Sequential FP16 VRAM Offloading** so all 3 flagship models run cleanly on a 4 GB RTX 3050. | Crisp polygons + overhead aerial domain filtering + full 3-way ablation study for Research Question 1—with zero `mmcv` build errors and zero model downgrades. |
| **2** | `LoveDA`/`DIOR` lack geographic CRS headers, and 10 m `Sentinel-2` cannot resolve small tanks/sheds. | **Two-Tier Dataset Strategy**: Tier 1 (`LoveDA` 0.3 m + `DIOR` 20 classes) runs on **Kaggle Free GPU** for RQ1 vision metrics; Tier 2 (0.3–0.6 m Esri TMS over **Bengaluru, India** + 0.6 m **Microsoft Planetary Computer NAIP** over **Houston** + 10 m Sentinel-2 strictly for macro features) pairs live with **OpenStreetMap (`osmnx 2.x`)** in PostGIS. | Real sub-meter GeoTIFFs join seamlessly with real OSM rivers/roads in PostGIS, while RQ1 benchmarks run fast and full-scale on Kaggle T4/P100 GPUs. |
| **3** | Raw AI masks cause PostGIS `TopologyException` errors and high query latency. | **3-Level Topology Engine**: Benchmarks `raw` vs. `python_morph` (SciPy + Shapely) vs. **Headless `GRASS GIS 8`** (`r.neighbors`, `r.to.vect -s`, `v.clean`, `v.generalize`). | Directly proves Research Question 2 (`% ST_IsValid`, vertex reduction, GIST index speedup) and showcases the professor's emphasized **GRASS GIS** stack. |
| **4** | LLM Text-to-SQL generates `ST_DWithin` on `EPSG:4326` (searching 500 *degrees*!) or unsafe SQL. | **Dual-Geometry Metric Storage (`geom_utm` + `geom_4326`) + `sqlglot` AST SQLGuard + Read-Only DB Role + 2-Step Self-Healing Retry Loop**. | Guarantees exact metric distances, blocks SQL injection/hallucinations, and achieves high execution accuracy. |
| **5** | Static queries miss spatial patterns taught in Module 1. | **Closed-Loop Dual-Intent Agent + Spatial Association Rule Miner ($A \Rightarrow B\,[s\%, c\%]$)** over Clementini 9-Intersection predicates (`ST_Intersects`, `ST_Within`, `ST_Touches`, `ST_DWithin`). | Complete neuro-symbolic system covering all 6 modules of DAS 703. |

---

## 2. Zero-Compromise Hybrid Compute Architecture (RTX 3050 4 GB + Kaggle Free GPU)

**DO NOT shrink models to fit 4 GB VRAM.** Use this exact split:

| Workload | Where It Runs | Models Used (Full Flagship) | How VRAM Is Kept Safe |
|---|---|---|---|
| **Live Demo / Single-AOI Interactive Queries (Phases 2–5)** | **Local RTX 3050 (4 GB VRAM)** | `grounding-dino-base` + `sam-vit-base` + `RemoteCLIP-ViT-L-14` | **Sequential Stage Loading in FP16**: Stage 1 loads GDINO (~0.95 GB) $\rightarrow$ extracts all tile boxes $\rightarrow$ frees GPU. Stage 2 loads SAM (~0.45 GB) $\rightarrow$ segments boxes in chunks of 8 $\rightarrow$ frees GPU. Stage 3 loads RemoteCLIP-ViT-L-14 (~0.85 GB) $\rightarrow$ scores dual-crops in mini-batches of 8 $\rightarrow$ frees GPU. **Peak VRAM: ~2.4 GB.** |
| **PostGIS, GRASS GIS, FastAPI, Streamlit, OSMnx, SQLGuard, RQ2 & RQ3 Benchmarks** | **Local Ryzen 7 + 16 GB RAM** | N/A (CPU / DB / LLM API) | Runs natively and instantaneously locally. |
| **Heavy RQ1 Quantitative Benchmark (`LoveDA` 100–200 images + `DIOR` 100–200 images across all 3 modes) — Phase 6** | **Kaggle Free GPU (T4 x2 / P100 16 GB)** | Full flagship models (`grounding-dino-base`, `sam-vit-base`, `RemoteCLIP-ViT-L-14`) | Agent generates a self-contained Kaggle script (`kaggle/kaggle_rq1_benchmark.py`), walks user step-by-step through running it on Kaggle, and imports the resulting CSVs/overlays from `data/kaggle_outputs/` locally. |
| **Optional Large Multi-Tile AOI Pre-Extraction (> 9 tiles)** | **Kaggle Free GPU** | Full flagship models | Agent provides `kaggle/kaggle_aoi_extractor.py` to produce GeoTIFF mask + JSON detections, which local Phase 3 ingests directly into PostGIS. |

---

## 3. System Architecture & End-to-End Data Flow

```text
+================================================================================+
|                     USER / STREAMLIT + LEAFMAP WEB UI                          |
|  1. Select AOI (Bengaluru / Houston NAIP / Upload GeoTIFF)                     |
|  2. Enter Natural Language Query:                                              |
|     "Find all unmapped solar farms within 500m of rivers not touching roads"   |
+=======================================+========================================+
                                        | HTTP POST /api/query
                                        v
+================================================================================+
|                   FASTAPI ORCHESTRATOR & NEURO-SYMBOLIC PLANNER                |
|  LLM Planner (Structured JSON via Pydantic) decomposes prompt into:            |
|   - known_osm_layers: ["waterways", "roads"]   (already in PostGIS)            |
|   - unmapped_vlm_targets: ["solar farm"]       (missing -> needs VLM!)         |
|   - spatial_operations: ["ST_DWithin(500m)", "NOT ST_Touches"]                 |
+===================+========================================+===================+
                    |                                        |
    [If target NOT cached for AOI]            [If target IS cached / after Step A]
                    v                                        |
+-------------------------------------------+                |
|  STAGE A: TERRA-OV SEQUENTIAL FP16 ENGINE |                |
|  (Peak VRAM < 2.8 GB on RTX 3050 4GB!)    |                |
|  1. Slice GeoTIFF (1024x1024, 128px ovlp) |                |
|  2. Load GDINO-base FP16 -> all tile boxes|                |
|     -> UNLOAD + empty_cache()             |                |
|  3. Load SAM-vit-base FP16 -> chunked     |                |
|     masks (chunk=8) -> UNLOAD             |                |
|  4. Load RemoteCLIP ViT-L-14 FP16 ->      |                |
|     dual-crop rerank (batch=8) -> UNLOAD  |                |
|  5. Geo-Space NMS & Mask Stitching        |                |
+-------------------+-----------------------+                |
                    | Binary Georeferenced GeoTIFF Mask      |
                    v                                        |
+-------------------------------------------+                |
|  STAGE B: TOPOLOGY & VECTORIZATION ENGINE |                |
|  Mode 1: Raw Polygonize (Baseline)        |                |
|  Mode 2: Python SciPy Morph + Shapely     |                |
|  Mode 3: GRASS GIS 8 Headless Pipeline:   |                |
|          r.neighbors -> r.to.vect -s ->   |                |
|          v.clean -> v.generalize          |                |
|  + Auto-UTM Reprojection & ST_MakeValid() |                |
+-------------------+-----------------------+                |
                    | Valid UTM Polygons                     |
                    v                                        v
+================================================================================+
|                  POSTGRESQL 16 + POSTGIS 3.4 SPATIAL DATABASE                  |
|  Tables (All with GIST R-Tree Index on geom_utm + geom_4326):                  |
|   - aois                  (study area footprints + utm_epsg + gsd_meters)      |
|   - osm_waterways         (rivers, canals, lakes from OSMnx 2.x)               |
|   - osm_roads             (road network from OSMnx 2.x)                        |
|   - osm_buildings         (mapped building footprints from OSMnx 2.x)          |
|   - vlm_extracted_features(class_label, confidence, cleaning_mode, geom_utm)   |
|   - extraction_cache_log  (prevents re-running GPU inference on same query)    |
+=======================================+========================================+
                                        | Schema DDL + Query Plan
                                        v
+================================================================================+
|             STAGE C: TEXT-TO-POSTGIS ENGINE & SQLGUARD VALIDATOR               |
|  1. LLM generates PostgreSQL/PostGIS SELECT query strictly over geom_utm       |
|  2. sqlglot AST Validator enforces:                                            |
|     - Strictly SELECT only (zero DDL/DML mutations)                            |
|     - Whitelisted tables only                                                  |
|     - NEVER uses ST_DWithin/ST_Area/ST_Buffer on geom_4326 (must use geom_utm) |
|  3. Executes as terrasql_reader (timeout=10s) + captures EXPLAIN ANALYZE       |
|  4. Self-Healing Retry Loop (max 2 attempts if Postgres returns error)         |
|  5. Optional Module 1 Spatial Association Rule Mining (Support & Confidence)   |
+=======================================+========================================+
                                        | GeoJSON Result + SQL + Latency Metrics
                                        v
+================================================================================+
|        INTERACTIVE MAP VISUALIZATION (LEAFMAP) & QGIS EXPORT (.gpkg)           |
+================================================================================+
```

---

## 4. Complete Software Stack, External Resources & Step-by-Step Acquisition Guide

During Setup (Prompt 1), the agent MUST inspect the user's PC first, detect what is already installed vs. missing, and guide the user step-by-step using the instructions below for **only the missing items**.

### 4.1 System Software Checklist & Setup Guides
1. **Python 3.10 or 3.11** (Required; avoid 3.13+ due to geospatial binary wheel compatibility).
   - Recommended: Create an isolated virtual environment `.venv` inside `terrasql/`.
2. **Git** (Required for automated phase-by-phase commits).
3. **Docker Desktop / Docker Engine + Compose** (Strongly recommended for PostgreSQL 16 + PostGIS 3.4).
   - *Windows:* Install Docker Desktop (`https://www.docker.com/products/docker-desktop/`), enable WSL2 backend, verify `docker --version` and `docker compose version`.
   - *Linux:* Install `docker.io` and `docker-compose-plugin`.
   - *Fallback (if Docker cannot be used):* Install native PostgreSQL 16 + PostGIS 3.4 extension via StackBuilder (Windows) or `apt install postgresql-16 postgis postgresql-16-postgis-3` (Ubuntu).
4. **GRASS GIS 8.3 or 8.4** (Strongly recommended for Phase 3 `grass_vclean` mode; Python fallback works if absent).
   - *Windows:* Download **OSGeo4W Network Installer** (`https://trac.osgeo.org/osgeo4w/`) $\rightarrow$ Advanced Install $\rightarrow$ search and check `grass` and `gdal` $\rightarrow$ add `C:\OSGeo4W\bin` to System PATH (or set `GRASS_BIN=C:\OSGeo4W\bin\grass84.bat` in `.env`).
   - *Ubuntu/WSL2:* `sudo apt update && sudo apt install -y grass grass-dev gdal-bin libgdal-dev`.
5. **QGIS 3.34+ LTR** (For final demo/report cartographic validation of exported `.gpkg` files — `https://qgis.org/download/`).

### 4.2 External API Keys & Cloud Accounts Required (All Free!)
1. **LLM API Key (Pick ONE — Groq Recommended):**
   - **Option A — Groq (Best Free Choice: Fast, Generous Quota):**
     1. Visit `https://console.groq.com/` and sign in with Google/GitHub.
     2. Click **API Keys** in the left sidebar $\rightarrow$ **Create API Key** $\rightarrow$ name it `terrasql`.
     3. Copy the key (`gsk_...`) and paste it into `.env` as `LLM_API_KEY=...` with `LLM_PROVIDER=groq`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=llama-3.3-70b-versatile`.
   - **Option B — Google Gemini Free Tier:**
     1. Visit `https://aistudio.google.com/apikey` $\rightarrow$ **Create API key**.
     2. Put into `.env` with `LLM_PROVIDER=gemini`, `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`, `LLM_MODEL=gemini-2.5-flash`.
   - **Option C — Ollama (100% Offline, No Key):**
     1. Install from `https://ollama.com`, run `ollama pull qwen2.5-coder:7b`.
     2. Set `LLM_PROVIDER=ollama`, `LLM_API_KEY=ollama`, `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=qwen2.5-coder:7b`.
2. **Kaggle Free GPU Account (Required for Phase 6 Heavy RQ1 Benchmarks):**
   1. Visit `https://www.kaggle.com/` and create/sign in to an account.
   2. Verify your phone number under **Settings $\rightarrow$ Phone Verification** (mandatory to unlock the free 30 hours/week GPU T4/P100 accelerator and Internet toggle inside notebooks).
   3. *(No Kaggle API key required locally unless you want CLI push; uploading the single generated script to a Kaggle Notebook in the browser takes 60 seconds.)*

### 4.3 Datasets & Pretrained Model Checkpoints (Zero Paid Accounts)
- **Pretrained Flagship Models (Auto-downloaded by Python via HuggingFace Hub):**
  - `chendelong/RemoteCLIP` (`RemoteCLIP-ViT-L-14.pt`, ~1.7 GB) — `https://huggingface.co/chendelong/RemoteCLIP`
  - `IDEA-Research/grounding-dino-base` (~938 MB) — `https://huggingface.co/IDEA-Research/grounding-dino-base`
  - `facebook/sam-vit-base` (~375 MB) — `https://huggingface.co/facebook/sam-vit-base`
- **Tier 2 Real Georeferenced AOIs (Auto-fetched locally in Phase 1 — No API Keys Needed):**
  - **Esri World Imagery TMS** (0.3–0.6 m, zoom 18) over **Bengaluru, India**:
    - `bengaluru_peenya`: `bbox = (77.5100, 13.0250, 77.5220, 13.0350)` (industrial sheds, warehouses, roads, water)
    - `bengaluru_airport_solar`: `bbox = (77.6950, 13.1950, 77.7100, 13.2050)` (solar arrays, aircraft, hangars)
  - **Microsoft Planetary Computer STAC NAIP** (0.6 m RGB-NIR COG, anonymous signing) over **Houston Ship Channel, USA**:
    - `houston_tanks`: `bbox = (-95.2150, 29.7200, -95.1950, 29.7350)` (storage tanks + industrial infrastructure adjacent to waterways)
  - **Microsoft Planetary Computer Sentinel-2 L2A** (10 m, strictly for macro features like large lakes / mega solar parks).
  - **OpenStreetMap Vectors** (Live via `OSMnx 2.x` Overpass API: `waterways`, `roads`, `buildings`).
- **Tier 1 Academic Vision Benchmarks (Downloaded directly inside Kaggle Notebook in Phase 6 — saves local bandwidth & runs 10$\times$ faster!):**
  - **LoveDA Val split** (0.3 m, Zenodo `https://zenodo.org/records/5706578/files/Val.zip`)
  - **DIOR** (20 classes, Kaggle Dataset / HuggingFace `https://huggingface.co/datasets/jxie/dior` or Kaggle `shishuwu/dior-dataset` attached directly inside Kaggle!)

### 4.4 `docker-compose.yml`
```yaml
services:
  postgis:
    image: postgis/postgis:16-3.4
    container_name: terrasql_postgis
    restart: unless-stopped
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-terrasql_admin}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-terrasql_pass}
      POSTGRES_DB: ${POSTGRES_DB:-terrasql}
    ports:
      - "${POSTGRES_PORT:-5432}:5432"
    volumes:
      - postgis_data:/var/lib/postgresql/data
      - ./db/schema.sql:/docker-entrypoint-initdb.d/01_schema.sql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-terrasql_admin} -d ${POSTGRES_DB:-terrasql}"]
      interval: 5s
      timeout: 5s
      retries: 10

volumes:
  postgis_data:
```

### 4.5 `requirements.txt`
> **Install PyTorch with CUDA FIRST** on the RTX 3050 machine:  
> `pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121`  
> Then install `pip install -r requirements.txt`.

```text
# Core Scientific & Deep Learning
transformers>=4.44.0
accelerate>=0.33.0
open_clip_torch>=2.26.1
huggingface_hub>=0.24.0
timm>=1.0.8
numpy>=1.26.0,<2.1.0
scipy>=1.12.0
scikit-image>=0.23.0
scikit-learn>=1.5.0
pillow>=10.3.0
opencv-python-headless>=4.9.0
psutil>=5.9.8

# Geospatial & Remote Sensing Stack
rasterio>=1.3.10
geopandas>=1.0.0
shapely>=2.0.5
pyproj>=3.6.1
fiona>=1.9.6
osmnx>=2.0.0
pystac-client>=0.8.2
planetary-computer>=1.0.0
xyzservices>=2024.6.0
mercantile>=1.2.1
requests>=2.32.0

# Database & Spatial SQL Safety
psycopg[binary]>=3.2.0
SQLAlchemy>=2.0.32
GeoAlchemy2>=0.15.2
sqlglot>=25.16.0

# LLM Orchestration
openai>=1.45.0
pydantic>=2.8.0
pydantic-settings>=2.4.0
python-dotenv>=1.0.1

# Backend API & Interactive Dashboard
fastapi>=0.112.0
uvicorn[standard]>=0.30.0
streamlit>=1.38.0
folium>=0.17.0
streamlit-folium>=0.22.0
leafmap>=0.36.0
matplotlib>=3.9.0
seaborn>=0.13.2
pandas>=2.2.2
tabulate>=0.9.0

# Testing
pytest>=8.3.0
httpx>=0.27.0
```

### 4.6 `.env.example`
```ini
# Database
POSTGRES_USER=terrasql_admin
POSTGRES_PASSWORD=terrasql_pass
POSTGRES_DB=terrasql
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
DATABASE_URL=postgresql+psycopg://terrasql_admin:terrasql_pass@localhost:5432/terrasql
READONLY_DATABASE_URL=postgresql+psycopg://terrasql_reader:terrasql_readonly_pass@localhost:5432/terrasql

# LLM Provider ("groq" | "gemini" | "ollama" | "openai")
LLM_PROVIDER=groq
LLM_API_KEY=REPLACE_WITH_YOUR_API_KEY
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=llama-3.3-70b-versatile

# Flagship Vision Models (NEVER downgrade — Sequential FP16 keeps VRAM < 2.8 GB on RTX 3050 4GB)
GDINO_MODEL_ID=IDEA-Research/grounding-dino-base
SAM_MODEL_ID=facebook/sam-vit-base
REMOTECLIP_VARIANT=ViT-L-14
DEVICE=auto
USE_FP16=true
SEQUENTIAL_VRAM_OFFLOAD=true
SAM_BOX_CHUNK_SIZE=8
REMOTECLIP_BATCH_SIZE=8

# Topology Backend ("auto" | "grass" | "python")
TOPOLOGY_BACKEND=auto
GRASS_BIN=grass

# Paths
DATA_DIR=./data
KAGGLE_OUTPUT_DIR=./data/kaggle_outputs
CHECKPOINT_DIR=./checkpoints
OUTPUT_DIR=./outputs
```

---

## 5. Exact Repository Directory Structure

```text
terrasql/
├── TERRASQL_MASTER_IMPLEMENTATION_PLAN.md
├── .terrasql_state.json                # Persistent phase-gate & PC spec state machine
├── README.md
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── .gitignore                          # Ignore .env, .venv/, data/, checkpoints/, outputs/, __pycache__/
│
├── db/
│   ├── schema.sql                      # PostGIS DDL, GIST R-Tree indexes, terrasql_reader role
│   └── connection.py                   # SQLAlchemy engines (admin + read-only safe runner)
│
├── src/
│   ├── __init__.py
│   ├── config.py                       # Pydantic Settings loader
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── crs_utils.py                # Auto-UTM zone EPSG & metric verification
│   │   ├── tms_fetcher.py              # Esri Satellite TMS -> projected UTM GeoTIFF
│   │   ├── stac_fetcher.py             # Microsoft Planetary Computer (NAIP 0.6m & Sentinel-2)
│   │   └── osm_loader.py               # OSMnx 2.x vector fetch -> PostGIS
│   ├── vision/
│   │   ├── __init__.py
│   │   ├── vram_manager.py             # Sequential FP16 CUDA memory manager for RTX 3050 4GB
│   │   ├── remoteclip_scorer.py        # RemoteCLIP ViT-L-14 dual-crop scorer (FP16-safe)
│   │   ├── gdino_sam_detector.py       # Decoupled GroundingDINO + SAM runners (never co-resident!)
│   │   ├── hybrid_extractor.py         # 3 modes: remoteclip_sliding, gdino_sam, terrasql_hybrid
│   │   └── tiled_inference.py          # 1024px tiler (128px overlap) + sequential 3-pass + Geo-NMS
│   ├── topology/
│   │   ├── __init__.py
│   │   ├── python_cleaner.py           # Raw vs. SciPy morph + Shapely make_valid/simplify
│   │   ├── grass_cleaner.py            # Headless GRASS GIS 8 CLI wrapper
│   │   ├── grass_worker_script.py      # Worker run inside `grass --tmp-project --exec`
│   │   └── postgis_ingestor.py         # Bulk polygon insert + ST_Multi/ST_MakeValid + metrics
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── schemas.py                  # Pydantic QueryPlan, SQLResponse, PipelineResponse
│   │   ├── llm_client.py               # Unified OpenAI-compatible client
│   │   ├── query_planner.py            # NL query -> known OSM layers + unmapped VLM targets
│   │   ├── sql_generator.py            # Schema-aware Text-to-PostGIS + self-healing retry loop
│   │   ├── sql_guard.py                # sqlglot AST validator (read-only + UTM meters safety)
│   │   ├── orchestrator.py             # Closed-loop controller + cache + Kaggle import hook
│   │   └── association_miner.py        # Module 1 Spatial Association Rule Mining (s%, c%)
│   └── api/
│       ├── __init__.py
│       └── main.py                     # FastAPI REST endpoints + QGIS .gpkg exporter
│
├── ui/
│   └── app.py                          # Streamlit + Folium/Leafmap interactive GIS dashboard
│
├── kaggle/
│   ├── kaggle_rq1_benchmark.py         # Self-contained Kaggle GPU script for LoveDA + DIOR RQ1
│   ├── kaggle_aoi_extractor.py         # Optional Kaggle GPU script for huge multi-tile GeoTIFFs
│   └── KAGGLE_RUN_INSTRUCTIONS.md      # Exact click-by-click Kaggle execution & download guide
│
├── evaluation/
│   ├── eval_rq1_importer.py            # Validates & parses Kaggle RQ1 CSVs into local outputs/
│   ├── eval_rq2_topology_latency.py    # Local RQ2: Raw vs Python vs GRASS + GIST vs SeqScan
│   ├── eval_rq3_text2sql.py            # Local RQ3: 30-query SQL accuracy + SQLGuard block rate
│   ├── benchmark_queries.json          # 30 curated geospatial NL queries + adversarial prompts
│   └── generate_report_plots.py        # 300-DPI Seaborn/Matplotlib figures for final report
│
├── scripts/
│   ├── inspect_system.py               # Audits PC specs (OS, CPU, RAM, GPU, Docker, GRASS, Git)
│   ├── verify_gate.py                  # Programmatically verifies .terrasql_state.json prerequisites
│   ├── setup_demo_aois.py              # Ingests bengaluru_peenya & houston_tanks AOIs
│   └── smoke_test.py                   # Phase 0 verification test suite
│
└── tests/
    ├── test_phase0_infra.py
    ├── test_phase1_ingestion.py
    ├── test_phase2_vision_vram.py
    ├── test_phase3_topology.py
    ├── test_phase4_agent_sqlguard.py
    └── test_phase5_api_e2e.py
```

---

## 6. Database Schema (`db/schema.sql`)

Create `db/schema.sql` verbatim:

```sql
CREATE EXTENSION IF NOT EXISTS postgis;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'terrasql_reader') THEN
        CREATE ROLE terrasql_reader LOGIN PASSWORD 'terrasql_readonly_pass';
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS aois (
    aoi_id          TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    source_type     TEXT NOT NULL,
    raster_path     TEXT NOT NULL,
    gsd_meters      DOUBLE PRECISION NOT NULL,
    utm_epsg        INTEGER NOT NULL,
    bbox_4326       GEOMETRY(Polygon, 4326) NOT NULL,
    bbox_utm        GEOMETRY(Polygon, 0) NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS osm_waterways (
    id              SERIAL PRIMARY KEY,
    aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
    osm_id          TEXT,
    name            TEXT,
    waterway_type   TEXT,
    geom_utm        GEOMETRY(Geometry, 0) NOT NULL,
    geom_4326       GEOMETRY(Geometry, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS osm_roads (
    id              SERIAL PRIMARY KEY,
    aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
    osm_id          TEXT,
    name            TEXT,
    highway_type    TEXT,
    geom_utm        GEOMETRY(Geometry, 0) NOT NULL,
    geom_4326       GEOMETRY(Geometry, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS osm_buildings (
    id              SERIAL PRIMARY KEY,
    aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
    osm_id          TEXT,
    name            TEXT,
    building_type   TEXT,
    area_sqm        DOUBLE PRECISION,
    geom_utm        GEOMETRY(Geometry, 0) NOT NULL,
    geom_4326       GEOMETRY(Geometry, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS vlm_extracted_features (
    id              SERIAL PRIMARY KEY,
    aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
    class_label     TEXT NOT NULL,
    extraction_mode TEXT NOT NULL,
    cleaning_mode   TEXT NOT NULL,
    confidence      DOUBLE PRECISION NOT NULL,
    remoteclip_prob DOUBLE PRECISION,
    gdino_score     DOUBLE PRECISION,
    area_sqm        DOUBLE PRECISION NOT NULL,
    vertex_count    INTEGER NOT NULL,
    is_valid_geom   BOOLEAN NOT NULL DEFAULT TRUE,
    geom_utm        GEOMETRY(MultiPolygon, 0) NOT NULL,
    geom_4326       GEOMETRY(MultiPolygon, 4326) NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS extraction_cache_log (
    cache_id        SERIAL PRIMARY KEY,
    aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
    class_label     TEXT NOT NULL,
    extraction_mode TEXT NOT NULL,
    cleaning_mode   TEXT NOT NULL,
    feature_count   INTEGER NOT NULL,
    inference_sec   DOUBLE PRECISION NOT NULL,
    cleaning_sec    DOUBLE PRECISION NOT NULL,
    invalid_raw_cnt INTEGER NOT NULL DEFAULT 0,
    invalid_cln_cnt INTEGER NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (aoi_id, class_label, extraction_mode, cleaning_mode)
);

CREATE INDEX IF NOT EXISTS idx_waterways_geom_utm ON osm_waterways USING GIST (geom_utm);
CREATE INDEX IF NOT EXISTS idx_waterways_aoi ON osm_waterways (aoi_id);
CREATE INDEX IF NOT EXISTS idx_roads_geom_utm ON osm_roads USING GIST (geom_utm);
CREATE INDEX IF NOT EXISTS idx_roads_aoi ON osm_roads (aoi_id);
CREATE INDEX IF NOT EXISTS idx_buildings_geom_utm ON osm_buildings USING GIST (geom_utm);
CREATE INDEX IF NOT EXISTS idx_buildings_aoi ON osm_buildings (aoi_id);
CREATE INDEX IF NOT EXISTS idx_vlm_geom_utm ON vlm_extracted_features USING GIST (geom_utm);
CREATE INDEX IF NOT EXISTS idx_vlm_aoi_class ON vlm_extracted_features (aoi_id, class_label, cleaning_mode);

GRANT USAGE ON SCHEMA public TO terrasql_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO terrasql_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO terrasql_reader;
```

---

## 7. Pre-Solved Reference Code for Tricky Components

> **Agent Directive:** Use these exact designs. Do NOT hold `GroundingDINO`, `SAM`, and `RemoteCLIP` on the RTX 3050 GPU simultaneously, or it will immediately throw `CUDA OutOfMemoryError`.

### 7.1 Automated PC Spec Audit Script (`scripts/inspect_system.py`)
Run this during Prompt 1 to discover real hardware/software facts and write them into `.terrasql_state.json`:

```python
from __future__ import annotations
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def _run(cmd: list[str]) -> str | None:
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=8)
        return out.strip()
    except Exception:
        return None


def inspect() -> dict:
    # Disk free space
    disk = shutil.disk_usage(Path.cwd())
    free_disk_gb = round(disk.free / (1024**3), 2)

    # RAM
    ram_gb = None
    try:
        import psutil
        ram_gb = round(psutil.virtual_memory().total / (1024**3), 2)
    except ImportError:
        ram_gb = -1

    # GPU via nvidia-smi (works even before PyTorch is installed)
    gpu_name, gpu_vram_gb = "None", 0.0
    smi = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    if smi:
        first_line = smi.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) == 2:
            gpu_name = parts[0]
            gpu_vram_gb = round(float(parts[1]) / 1024.0, 2)

    # PyTorch CUDA check
    cuda_available = False
    try:
        import torch
        cuda_available = bool(torch.cuda.is_available())
    except ImportError:
        cuda_available = False

    # Check GRASS binary (Linux/Mac/Windows OSGeo4W)
    grass_bin = shutil.which("grass") or shutil.which("grass84") or shutil.which("grass83")
    if not grass_bin and platform.system() == "Windows":
        for cand in [r"C:\OSGeo4W\bin\grass84.bat", r"C:\OSGeo4W\bin\grass83.bat"]:
            if Path(cand).exists():
                grass_bin = cand
                break

    return {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "cpu": platform.processor() or "Unknown",
        "ram_gb": ram_gb,
        "gpu_name": gpu_name,
        "gpu_vram_gb": gpu_vram_gb,
        "cuda_available": cuda_available,
        "python_version": sys.version.split()[0],
        "docker_available": shutil.which("docker") is not None,
        "docker_running": _run(["docker", "info"]) is not None,
        "grass_available": grass_bin is not None,
        "grass_bin": grass_bin,
        "git_available": shutil.which("git") is not None,
        "free_disk_gb": free_disk_gb,
    }


if __name__ == "__main__":
    specs = inspect()
    print(json.dumps(specs, indent=2))
```

### 7.2 Sequential FP16 VRAM Manager (`src/vision/vram_manager.py`)
Guarantees that **all 3 flagship models** run cleanly on an **RTX 3050 4 GB VRAM** without OOM errors:

```python
from __future__ import annotations
import gc
from contextlib import contextmanager
import torch


def resolve_device(requested: str = "auto") -> str:
    if requested != "auto":
        return requested
    return "cuda" if torch.cuda.is_available() else "cpu"


def free_vram() -> None:
    """Aggressively release GPU memory between sequential pipeline stages."""
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()


def log_vram(tag: str) -> None:
    if torch.cuda.is_available():
        alloc_mb = torch.cuda.memory_allocated() / (1024**2)
        peak_mb = torch.cuda.max_memory_allocated() / (1024**2)
        print(f"[VRAM:{tag}] allocated={alloc_mb:.0f} MB | peak={peak_mb:.0f} MB")


@contextmanager
def sequential_gpu_stage(model: torch.nn.Module, device: str, use_fp16: bool = True, tag: str = "stage"):
    """Move ONE flagship model to GPU in FP16 for its stage, then immediately offload back to CPU."""
    dtype = torch.float16 if (use_fp16 and device.startswith("cuda")) else torch.float32
    try:
        model.to(device=device, dtype=dtype)
        model.eval()
        yield model
    finally:
        model.to("cpu")
        log_vram(tag)
        free_vram()
```

### 7.3 Decoupled 3-Pass Sequential Tiled Inference (`src/vision/tiled_inference.py` Architecture)
**CRITICAL DESIGN FOR 4 GB VRAM:** Do **NOT** loop `for tile in tiles: run GDINO -> run SAM -> run RemoteCLIP` (that swaps weights 3$\times$ per tile!). Instead, run **3 sequential passes across all tiles of the AOI**:
- **Pass 1 (GroundingDINO-base FP16 on GPU):** Slice GeoTIFF into $1024 \times 1024$ tiles (128 px overlap) $\rightarrow$ run `GroundingDINO-base` across every tile $\rightarrow$ store tile boxes in RAM $\rightarrow$ **unload GDINO to CPU & `free_vram()`**.
- **Pass 2 (SAM-vit-base FP16 on GPU):** Load `SAM-vit-base` $\rightarrow$ for each tile with boxes, segment boxes in chunks of `SAM_BOX_CHUNK_SIZE=8` (nested 3D `input_boxes=[chunk]`) $\rightarrow$ save boolean masks in RAM $\rightarrow$ **unload SAM to CPU & `free_vram()`**.
- **Pass 3 (RemoteCLIP-ViT-L-14 FP16 on GPU):** Load `RemoteCLIP-ViT-L-14` $\rightarrow$ score tight + 1.5$\times$ context crops in mini-batches of `REMOTECLIP_BATCH_SIZE=8` $\rightarrow$ fuse $S_{\text{final}} = 0.4 \cdot S_{\text{GDINO}} + 0.6 \cdot P_{\text{RemoteCLIP}}$ $\rightarrow$ **unload RemoteCLIP & `free_vram()`**.
- **Pass 4 (CPU Geo-Space NMS & Mask Stitching):** Project surviving masks to GeoTIFF pixel coordinates, deduplicate overlap boxes with IoU $> 0.4$, write georeferenced binary mask GeoTIFF + JSON detections metadata.

*(This cuts model-swapping overhead to literally 3 swaps total per AOI while keeping RTX 3050 peak VRAM under 2.8 GB!)*

### 7.4 `RemoteCLIP-ViT-L-14` FP16 Dual-Crop Scorer (`src/vision/remoteclip_scorer.py`)
```python
from __future__ import annotations
from typing import List, Tuple
import numpy as np
import torch
import open_clip
from PIL import Image
from huggingface_hub import hf_hub_download
from src.vision.vram_manager import free_vram

DEFAULT_NEGATIVES = [
    "bare soil and dirt",
    "trees and green vegetation",
    "water surface",
    "empty road pavement",
    "residential rooftops",
    "unstructured background",
]

PROMPT_TEMPLATES = [
    "a satellite image of {}",
    "an overhead aerial view of {}",
    "remote sensing imagery showing {}",
]


class RemoteCLIPScorer:
    def __init__(
        self,
        model_name: str = "ViT-L-14",
        checkpoint_dir: str = "./checkpoints",
        device: str = "cuda",
        use_fp16: bool = True,
        batch_size: int = 8,
    ) -> None:
        self.device = device if (device == "cpu" or torch.cuda.is_available()) else "cpu"
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.batch_size = batch_size
        self.model_name = model_name
        self.ckpt_path = hf_hub_download(
            repo_id="chendelong/RemoteCLIP",
            filename=f"RemoteCLIP-{model_name}.pt",
            cache_dir=checkpoint_dir,
        )
        self.model = None
        self.preprocess = None
        self.tokenizer = open_clip.get_tokenizer(model_name)

    def load(self) -> None:
        if self.model is not None:
            return
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(self.model_name)
        state = torch.load(self.ckpt_path, map_location="cpu", weights_only=True)
        self.model.load_state_dict(state)
        dtype = torch.float16 if self.use_fp16 else torch.float32
        self.model = self.model.to(device=self.device, dtype=dtype).eval()

    def unload(self) -> None:
        if self.model is not None:
            del self.model
            self.model = None
            free_vram()

    @torch.no_grad()
    def _encode_prompt_ensemble(self, class_labels: List[str]) -> torch.Tensor:
        embs = []
        for label in class_labels:
            prompts = [tpl.format(label) for tpl in PROMPT_TEMPLATES]
            tokens = self.tokenizer(prompts).to(self.device)
            with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
                feat = self.model.encode_text(tokens).float()
            feat = feat / feat.norm(dim=-1, keepdim=True)
            mean_feat = feat.mean(dim=0)
            embs.append(mean_feat / mean_feat.norm(dim=-1, keepdim=True))
        return torch.stack(embs, dim=0)

    @staticmethod
    def _extract_dual_crops(
        image: Image.Image,
        box_xyxy: Tuple[float, float, float, float],
        mask: np.ndarray | None = None,
        context_scale: float = 1.5,
    ) -> Tuple[Image.Image, Image.Image]:
        w, h = image.size
        x1, y1, x2, y2 = [int(round(v)) for v in box_xyxy]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, max(x1 + 2, x2)), min(h, max(y1 + 2, y2))

        tight_arr = np.array(image.crop((x1, y1, x2, y2))).copy()
        if mask is not None:
            sub_mask = mask[y1:y2, x1:x2]
            tight_arr[~sub_mask] = (tight_arr[~sub_mask] * 0.25).astype(np.uint8)
        tight_crop = Image.fromarray(tight_arr)

        bw, bh = x2 - x1, y2 - y1
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        cw, ch = bw * context_scale, bh * context_scale
        cx1, cy1 = max(0, int(cx - cw / 2)), max(0, int(cy - ch / 2))
        cx2, cy2 = min(w, int(cx + cw / 2)), min(h, int(cy + ch / 2))
        context_crop = image.crop((cx1, cy1, max(cx1 + 2, cx2), max(cy1 + 2, cy2)))
        return tight_crop, context_crop

    @torch.no_grad()
    def score_candidates(
        self,
        image: Image.Image,
        target_label: str,
        boxes_xyxy: List[Tuple[float, float, float, float]],
        masks: List[np.ndarray] | None = None,
        negatives: List[str] | None = None,
    ) -> List[float]:
        if not boxes_xyxy:
            return []
        self.load()
        neg_list = [n for n in (negatives or DEFAULT_NEGATIVES) if target_label.lower() not in n.lower()]
        text_embs = self._encode_prompt_ensemble([target_label] + neg_list)
        all_probs: List[float] = []

        for start in range(0, len(boxes_xyxy), self.batch_size):
            end = start + self.batch_size
            tight_list, ctx_list = [], []
            for idx in range(start, min(end, len(boxes_xyxy))):
                m = masks[idx] if masks is not None else None
                t_img, c_img = self._extract_dual_crops(image, boxes_xyxy[idx], m)
                tight_list.append(self.preprocess(t_img))
                ctx_list.append(self.preprocess(c_img))

            dtype = torch.float16 if self.use_fp16 else torch.float32
            t_batch = torch.stack(tight_list).to(device=self.device, dtype=dtype)
            c_batch = torch.stack(ctx_list).to(device=self.device, dtype=dtype)

            with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
                f_t = self.model.encode_image(t_batch).float()
                f_c = self.model.encode_image(c_batch).float()
            f_t = f_t / f_t.norm(dim=-1, keepdim=True)
            f_c = f_c / f_c.norm(dim=-1, keepdim=True)
            f_fused = 0.6 * f_t + 0.4 * f_c
            f_fused = f_fused / f_fused.norm(dim=-1, keepdim=True)
            probs = (25.0 * (f_fused @ text_embs.T)).softmax(dim=-1)[:, 0]
            all_probs.extend(probs.cpu().tolist())

        return all_probs
```

### 7.5 Decoupled `GroundingDINO` & `SAM` Runners (`src/vision/gdino_sam_detector.py`)
```python
from __future__ import annotations
from typing import Dict, List, Any
import numpy as np
import torch
from PIL import Image
from transformers import (
    AutoProcessor,
    AutoModelForZeroShotObjectDetection,
    SamModel,
    SamProcessor,
)
from torchvision.ops import nms
from src.vision.vram_manager import free_vram


class GroundingDINORunner:
    def __init__(self, model_id: str = "IDEA-Research/grounding-dino-base", device: str = "cuda", use_fp16: bool = True):
        self.model_id = model_id
        self.device = device if (device == "cpu" or torch.cuda.is_available()) else "cpu"
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.processor = None
        self.model = None

    def load(self) -> None:
        if self.model is not None:
            return
        self.processor = AutoProcessor.from_pretrained(self.model_id)
        dtype = torch.float16 if self.use_fp16 else torch.float32
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(
            self.model_id, torch_dtype=dtype
        ).to(self.device).eval()

    def unload(self) -> None:
        if self.model is not None:
            del self.model
            self.model = None
            free_vram()

    @torch.no_grad()
    def predict_boxes(
        self,
        image: Image.Image,
        target_label: str,
        box_threshold: float = 0.18,
        text_threshold: float = 0.18,
        nms_iou: float = 0.5,
        max_boxes: int = 48,
    ) -> List[Dict[str, Any]]:
        self.load()
        rgb = image.convert("RGB")
        # CRITICAL: GroundingDINO requires lowercase text ending with a period
        prompt = target_label.strip().lower()
        if not prompt.endswith("."):
            prompt += "."

        inputs = self.processor(images=rgb, text=prompt, return_tensors="pt").to(self.device)
        with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
            outputs = self.model(**inputs)

        post_kwargs = {
            "outputs": outputs,
            "input_ids": inputs.input_ids,
            "target_sizes": [rgb.size[::-1]],
        }
        try:
            res = self.processor.post_process_grounded_object_detection(
                **post_kwargs, threshold=box_threshold, text_threshold=text_threshold
            )[0]
        except TypeError:
            res = self.processor.post_process_grounded_object_detection(
                **post_kwargs, box_threshold=box_threshold, text_threshold=text_threshold
            )[0]

        boxes, scores = res["boxes"], res["scores"]
        if len(boxes) == 0:
            return []
        keep = nms(boxes.float(), scores.float(), nms_iou)[:max_boxes]
        return [
            {"box": boxes[i].float().cpu().tolist(), "gdino_score": float(scores[i].item())}
            for i in keep
        ]


class SAMRunner:
    def __init__(self, model_id: str = "facebook/sam-vit-base", device: str = "cuda", use_fp16: bool = True, chunk_size: int = 8):
        self.model_id = model_id
        self.device = device if (device == "cpu" or torch.cuda.is_available()) else "cpu"
        self.use_fp16 = use_fp16 and self.device.startswith("cuda")
        self.chunk_size = chunk_size
        self.processor = None
        self.model = None

    def load(self) -> None:
        if self.model is not None:
            return
        self.processor = SamProcessor.from_pretrained(self.model_id)
        dtype = torch.float16 if self.use_fp16 else torch.float32
        self.model = SamModel.from_pretrained(self.model_id, torch_dtype=dtype).to(self.device).eval()

    def unload(self) -> None:
        if self.model is not None:
            del self.model
            self.model = None
            free_vram()

    @torch.no_grad()
    def segment_boxes(self, image: Image.Image, boxes: List[List[float]]) -> List[Dict[str, Any]]:
        if not boxes:
            return []
        self.load()
        rgb = image.convert("RGB")
        results: List[Dict[str, Any]] = []
        for start in range(0, len(boxes), self.chunk_size):
            chunk = boxes[start : start + self.chunk_size]
            # CRITICAL: 3D nested list [chunk] -> shape (1, num_boxes, 4)
            sam_inputs = self.processor(rgb, input_boxes=[chunk], return_tensors="pt").to(self.device)
            with torch.amp.autocast(device_type="cuda", enabled=self.use_fp16):
                sam_outputs = self.model(**sam_inputs)
            masks = self.processor.image_processor.post_process_masks(
                sam_outputs.pred_masks.float().cpu(),
                sam_inputs["original_sizes"].cpu(),
                sam_inputs["reshaped_input_sizes"].cpu(),
            )[0]
            iou_preds = sam_outputs.iou_scores[0].float().cpu()
            for i in range(len(chunk)):
                best_idx = int(torch.argmax(iou_preds[i]).item())
                mask_bool = (masks[i, best_idx].numpy() > 0.0)
                results.append({"mask": mask_bool, "sam_iou": float(iou_preds[i, best_idx].item())})
        return results
```

### 7.6 Auto-UTM, OSMnx 2.x, GRASS GIS 8, and `sqlglot` SQLGuard Snippets
Use these exact implementations:
- **Auto-UTM (`src/ingestion/crs_utils.py`):** `zone = int(math.floor((lon + 180.0) / 6.0)) + 1`; return `32600 + zone` if `lat >= 0` else `32700 + zone`.
- **OSMnx 2.x (`src/ingestion/osm_loader.py`):** ALWAYS pass `ox.features_from_bbox(bbox=(west, south, east, north), tags=tags)` (single 4-tuple!).
- **Headless GRASS GIS 8 (`src/topology/grass_cleaner.py` + `grass_worker_script.py`):** Invoke `[grass_bin, "--tmp-project", f"EPSG:{utm_epsg}", "--exec", sys.executable, worker_path, mask_tif, out_gpkg, min_area, simplify_tol]` running `r.in.gdal -o` $\rightarrow$ `r.mapcalc` (`if(raw_mask > 0, 1, null())`) $\rightarrow$ `r.neighbors method=mode size=3` $\rightarrow$ `r.to.vect -s type=area` $\rightarrow$ `v.clean tool=break,rmdupl,rmarea` $\rightarrow$ `v.generalize method=douglas` $\rightarrow$ `v.out.ogr format=GPKG`. Gracefully fall back to `python_morph` if `grass` CLI is absent.
- **`sqlglot` SQLGuard (`src/agent/sql_guard.py`):** Parse with `sqlglot.parse(cleaned, read="postgres")`, allow ONLY single `exp.Select`/`exp.Union`, reject all DDL/DML nodes, whitelist tables `{"aois", "osm_waterways", "osm_roads", "osm_buildings", "vlm_extracted_features"}` (+ CTE aliases), and regex-reject `ST_DWithin|ST_Distance|ST_Buffer|ST_Area|ST_Length` whenever called on `geom_4326`.

---

## 8. Phased Roadmap, Acceptance Tests, Git Commits & Manual Handoffs

**STRICT RULE:** At the start of every phase invocation (Prompt 2), run `python scripts/verify_gate.py`. If ANY prerequisite or pending manual action from the prior step is incomplete, **HALT IMMEDIATELY** and guide the user step-by-step to finish it before proceeding.

### Setup Step (Triggered by Prompt 1 — One-Time Setup & Environment Audit)
- **Agent Tasks:**
  1. Run `python scripts/inspect_system.py` (create it first if missing) to collect the user's real PC specs (OS, CPU, RAM, GPU, VRAM, CUDA, Python, Docker, GRASS GIS, Git, free disk).
  2. Initialize Git repo (`git init` if not already initialized) and create `.gitignore`, `.env.example`, `scripts/verify_gate.py`, and `.terrasql_state.json`.
  3. Inspect what external software, API keys, or accounts are missing on the user's machine.
  4. Write every missing external item into `.terrasql_state.json -> pending_manual_actions` and set `"status": "AWAITING_USER_SETUP"`.
  5. Present a crystal-clear, numbered, step-by-step setup guide telling the user **everything** they need to install/configure externally (Virtual env + PyTorch CUDA, Docker Desktop, GRASS GIS 8 optional install, Groq/Gemini API key in `.env`, Kaggle account verification for Phase 6) before sending Prompt 2.

---

### Phase 0: Core Infrastructure, PostGIS Schema & Read-Only Security
- **Gate Check:** `.env` exists with real `LLM_API_KEY`, Python `.venv` active with dependencies installed, Docker running (or native Postgres/PostGIS running).
- **Build:** Directory skeleton (Section 5), `docker-compose.yml`, `requirements.txt`, `db/schema.sql`, `src/config.py`, `db/connection.py`, `scripts/smoke_test.py`, `tests/test_phase0_infra.py`.
- **Mandatory Tests (`pytest tests/test_phase0_infra.py -v` + `python scripts/smoke_test.py`):**
  - Verifies PostGIS 3.4 extension active and all 6 tables + GIST indexes exist.
  - Verifies `terrasql_reader` can `SELECT` from `aois` and **raises `InsufficientPrivilege` on `DELETE`/`DROP`**.
  - Verifies `torch.cuda.is_available()` on RTX 3050 (prints exact GPU name & VRAM) and checks `LLM_API_KEY` responds to a lightweight test ping.
- **Git Commit:** `git commit -m "feat(phase-0): initialize project skeleton, PostGIS schema, read-only role, and infra smoke tests"`
- **Manual Actions Needed Before Phase 1:** None (unless Docker/env check failed).

---

### Phase 1: Real Sub-Meter GeoTIFF & OSMnx 2.x Ingestion Pipeline
- **Gate Check:** Phase 0 completed & verified in `.terrasql_state.json`.
- **Build:** `src/ingestion/crs_utils.py`, `tms_fetcher.py`, `stac_fetcher.py`, `osm_loader.py`, `scripts/setup_demo_aois.py`, `tests/test_phase1_ingestion.py`.
- **Run:** Execute `python scripts/setup_demo_aois.py` to ingest `bengaluru_peenya` (Esri TMS 0.3–0.6 m, UTM 43N `EPSG:32643`) and `houston_tanks` (Planetary Computer NAIP 0.6 m, UTM 15N `EPSG:32615`) + live OSM waterways, roads, and buildings into PostGIS.
- **Mandatory Tests (`pytest tests/test_phase1_ingestion.py -v`):**
  - Unit tests `get_utm_epsg(77.515, 13.030) == 32643` and `get_utm_epsg(-95.205, 29.727) == 32615`.
  - Verifies both GeoTIFFs exist, have projected meter CRS (`crs.is_projected == True`), and non-zero RGB pixels.
  - Verifies PostGIS `aois`, `osm_waterways`, `osm_roads`, and `osm_buildings` contain valid geometries aligned inside the AOI bounding boxes.
- **Git Commit:** `git commit -m "feat(phase-1): add Esri TMS, Planetary Computer NAIP/S2, and OSMnx 2.x PostGIS ingestion"`

---

### Phase 2: Zero-Compromise Open-Vocabulary Vision Engine (`TerraSQL-OV` Sequential FP16)
- **Gate Check:** Phase 1 completed & verified.
- **Build:** `src/vision/vram_manager.py`, `remoteclip_scorer.py`, `gdino_sam_detector.py`, `hybrid_extractor.py` (all 3 modes: `remoteclip_sliding`, `gdino_sam`, `terrasql_hybrid`), `tiled_inference.py` (3-pass sequential FP16 engine + Geo-NMS), `kaggle/kaggle_aoi_extractor.py`, `tests/test_phase2_vision_vram.py`.
- **Mandatory Tests (`pytest tests/test_phase2_vision_vram.py -v`):**
  - Verifies full flagship `grounding-dino-base` + `sam-vit-base` + `RemoteCLIP-ViT-L-14` run sequentially on a real `houston_tanks` crop with prompt `"storage tank"` **without CUDA OOM**, asserting `torch.cuda.max_memory_allocated() < 3.5 * 1024**3`.
  - Verifies `RemoteCLIP` reranking produces valid probabilities in $[0, 1]$ and suppresses synthetic negative/background noise.
  - Saves visual detection overlay PNG under `outputs/phase2_verification_overlay.png`.
- **Git Commit:** `git commit -m "feat(phase-2): implement sequential FP16 GroundingDINO+SAM+RemoteCLIP hybrid extractor"`
- **Manual Action (Optional Inspection):** Tell user to open `outputs/phase2_verification_overlay.png` to visually inspect extracted polygons.

---

### Phase 3: Dual Topology Cleaning Engine (Python + Headless GRASS GIS 8) & PostGIS Ingestor
- **Gate Check:** Phase 2 completed & verified.
- **Build:** `src/topology/python_cleaner.py` (`raw` + `python_morph`), `grass_cleaner.py`, `grass_worker_script.py`, `postgis_ingestor.py`, `tests/test_phase3_topology.py`.
- **Mandatory Tests (`pytest tests/test_phase3_topology.py -v`):**
  - Tests synthetic mask containing 1-pixel speckles, jagged staircases, and self-intersecting bowtie corners: confirms `python_morph` achieves 100% `ST_IsValid`, removes slivers $< 15\,\text{m}^2$, and reduces vertex count by $> 40\%$.
  - If `grass` is available, runs `grass_vclean` on the same mask and confirms valid GeoPackage + PostGIS insertion; if `grass` is absent, verifies automatic graceful fallback to `python_morph`.
  - Runs full ingestion of Phase 2's `houston_tanks` (`"storage tank"`) mask into `vlm_extracted_features` and verifies `extraction_cache_log` entry + GIST index health.
- **Git Commit:** `git commit -m "feat(phase-3): add Raw/Python/GRASS GIS 8 topology cleaning and PostGIS polygon ingestor"`

---

### Phase 4: Neuro-Symbolic Planner, Text-to-PostGIS SQL Agent, SQLGuard & Rule Miner
- **Gate Check:** Phase 3 completed & verified.
- **Build:** `src/agent/schemas.py`, `llm_client.py`, `query_planner.py`, `sql_guard.py`, `sql_generator.py` (with 2-retry self-healing loop + `EXPLAIN ANALYZE`), `association_miner.py` (Module 1 $A \Rightarrow B\,[s\%, c\%]$), `orchestrator.py`, `tests/test_phase4_agent_sqlguard.py`.
- **Mandatory Tests (`pytest tests/test_phase4_agent_sqlguard.py -v`):**
  - Tests `sql_guard` against 10+ adversarial cases (`DROP TABLE`, `DELETE`, multi-statement injection, unknown table, `ST_DWithin` on `geom_4326`, valid CTEs with `geom_utm`).
  - Runs end-to-end orchestrator query: `"Find all storage tanks within 500 meters of waterways"` on `houston_tanks`, verifying: (a) cache hit or VLM extraction, (b) valid PostGIS SQL using `geom_utm`, (c) real GeoJSON output + `EXPLAIN ANALYZE` timing, (d) Spatial Association Rules computed cleanly.
- **Git Commit:** `git commit -m "feat(phase-4): build neuro-symbolic planner, sqlglot SQLGuard, self-healing PostGIS agent, and rule miner"`

---

### Phase 5: FastAPI Backend, Interactive Streamlit/Leafmap Dashboard & QGIS Exporter
- **Gate Check:** Phase 4 completed & verified.
- **Build:** `src/api/main.py` (`/api/aois`, `/api/aois/create`, `/api/query`, `/api/export/gpkg/{aoi_id}`), `ui/app.py` (Streamlit + Folium/Leafmap interactive satellite map + SQL/`EXPLAIN` inspector + Association Rules tab + QGIS `.gpkg` download), `tests/test_phase5_api_e2e.py`.
- **Mandatory Tests (`pytest tests/test_phase5_api_e2e.py -v`):**
  - Uses FastAPI `TestClient` to test `/api/aois`, `/api/query` (verifying cached query responds fast with valid GeoJSON), and `/api/export/gpkg/houston_tanks` (verifying exported `.gpkg` opens cleanly in `geopandas`/`fiona` with multiple layers).
- **Git Commit:** `git commit -m "feat(phase-5): build FastAPI service, Streamlit+Leafmap GIS dashboard, and QGIS GeoPackage export"`
- **Manual Verification:** Guide user step-by-step to start FastAPI + Streamlit locally and test a query in the browser + open the exported `.gpkg` in QGIS.

---

### Phase 6: Scientific Evaluation, Kaggle RQ1 Benchmark & Publication Plots (Two-Step Gate!)
Phase 6 uses **Kaggle Free GPU** for heavy RQ1 evaluation (`LoveDA` + `DIOR`) so there is **zero compromise** on benchmark sample size or model quality!

- **Phase 6A (Local RQ2 + RQ3 + Kaggle Script Preparation):**
  1. Build and run `evaluation/eval_rq2_topology_latency.py` locally (measures `raw` vs `python_morph` vs `grass_vclean` validity, vertex counts, slivers, and `EXPLAIN ANALYZE` latency with GIST ON vs. OFF) $\rightarrow$ saves `outputs/rq2_topology_latency.csv`.
  2. Build and run `evaluation/eval_rq3_text2sql.py` + `evaluation/benchmark_queries.json` (30 curated geospatial + adversarial queries) locally $\rightarrow$ saves `outputs/rq3_text2sql_results.csv`.
  3. Build self-contained `kaggle/kaggle_rq1_benchmark.py` and `kaggle/KAGGLE_RUN_INSTRUCTIONS.md` that downloads `LoveDA Val` + `DIOR` directly on Kaggle, evaluates all 3 modes (`remoteclip_sliding`, `gdino_sam`, `terrasql_hybrid`) with full flagship models (`grounding-dino-base`, `sam-vit-base`, `RemoteCLIP-ViT-L-14`), and exports:
     - `rq1_loveda_results.csv`
     - `rq1_dior_results.csv`
     - `rq1_qualitative_grid.png`
  4. Commit Phase 6A, set `.terrasql_state.json`:
     - `status = "AWAITING_KAGGLE_ARTIFACTS"`
     - `required_external_artifacts = ["data/kaggle_outputs/rq1_loveda_results.csv", "data/kaggle_outputs/rq1_dior_results.csv"]`
  5. **STOP and give the user exact click-by-click instructions** on how to open Kaggle, enable **GPU T4 x2** and **Internet ON**, upload/paste `kaggle/kaggle_rq1_benchmark.py`, run it, download the 3 output files, and place them into `data/kaggle_outputs/`.

- **Phase 6B (Triggered on next Prompt 2 ONLY AFTER `verify_gate.py` confirms Kaggle CSVs exist in `data/kaggle_outputs/`):**
  1. Run `evaluation/eval_rq1_importer.py` to validate schemas and zero-NaN metrics on the downloaded Kaggle CSVs.
  2. Run `evaluation/generate_report_plots.py` to generate 300-DPI publication charts (`outputs/rq1_miou_ablation.png`, `outputs/rq2_topology_latency.png`, `outputs/rq3_sql_accuracy.png`) and print final Markdown summary tables for the DAS 703 final report.
  3. Polish `README.md` with architecture diagram, setup steps, real measured benchmark tables, and embedded charts.
  4. Run full `pytest tests/ -v`, commit final results (`feat(phase-6): complete RQ1-RQ3 scientific benchmarks, Kaggle validation, and report plots`), and mark `"status": "PROJECT_COMPLETE"` in `.terrasql_state.json`.

---

## 9. Strict Anti-Pitfall Guardrails for the Coding Agent

1. **NEVER load two vision models onto CUDA simultaneously** on the user's RTX 3050 (4 GB VRAM). Always unload (`del` + `gc.collect()` + `torch.cuda.empty_cache()`) between `GroundingDINO`, `SAM`, and `RemoteCLIP`.
2. **NEVER downgrade models** (`grounding-dino-base`, `sam-vit-base`, `RemoteCLIP-ViT-L-14`) unless the user explicitly overrides this rule. Use Sequential FP16 + Kaggle Free GPU instead.
3. **NEVER bypass `.terrasql_state.json` gate checks.** If a manual user step or Kaggle artifact is missing, STOP and instruct the user.
4. **NEVER use `EPSG:4326` inside metric PostGIS functions** (`ST_DWithin`, `ST_Distance`, `ST_Area`, `ST_Buffer`, `ST_Length`). Always use `geom_utm`.
5. **ALWAYS filter by `aoi_id`** in every PostGIS query (since `geom_utm` has SRID 0 per local UTM zone).
6. **NEVER call legacy `ox.features_from_bbox(north, south, east, west, tags)`** — `osmnx >= 2.0` requires `bbox=(west, south, east, north)`.
7. **ALWAYS format GroundingDINO prompts in lowercase ending with a period** (e.g., `"solar farm."`).
8. **ALWAYS wrap `SamProcessor` `input_boxes` 3 levels deep** (`input_boxes=[chunk]`) with `chunk_size=8`.
9. **NEVER install `mmcv`, `mmdet`, or `mmsegmentation`.**
10. **ALWAYS wrap VLM polygons with `ST_Multi(ST_MakeValid(...))`** before inserting into `vlm_extracted_features`.
11. **ALWAYS execute LLM SQL via `terrasql_reader`** after `sql_guard.validate_postgis_sql()` passes.
12. **NEVER commit `.env`, API keys, `.venv/`, `checkpoints/`, or raw datasets to Git.**

---

## 10. Academic References & Official Documentation

1. **RemoteCLIP:** Liu, F., et al. (2024). *IEEE TGRS*, 62, pp. 1–16. `https://arxiv.org/abs/2306.11029` | Weights: `https://huggingface.co/chendelong/RemoteCLIP`
2. **AerOSeg:** Dutta, S., et al. (2025). *IEEE/CVF CVPRW (EarthVision)*. `https://arxiv.org/abs/2504.09203`
3. **LoveDA:** Wang, J., et al. (2021). *NeurIPS Datasets & Benchmarks*. `https://zenodo.org/records/5706578`
4. **DIOR:** Li, K., et al. (2020). *ISPRS J. Photogrammetry & Remote Sensing*, 159, pp. 296–307. `https://arxiv.org/abs/1909.00133`
5. **GroundingDINO:** `https://huggingface.co/IDEA-Research/grounding-dino-base`
6. **Segment Anything (SAM):** `https://huggingface.co/facebook/sam-vit-base`
7. **Microsoft Planetary Computer STAC:** `https://planetarycomputer.microsoft.com/docs/quickstarts/reading-stac/`
8. **OSMnx 2.x Docs:** `https://osmnx.readthedocs.io/en/stable/user-reference.html`
9. **GRASS GIS 8 Manuals:** `https://grass.osgeo.org/grass-stable/manuals/v.clean.html`
10. **PostGIS Docs:** `https://postgis.net/docs/`