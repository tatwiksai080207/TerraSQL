# TerraSQL: Open Vocabulary Vision Language Segmentation and Automated Spatial Querying in PostGIS

TerraSQL is an open vocabulary geospatial artificial intelligence system developed for the DAS 703 course project. The platform connects high resolution aerial remote sensing imagery, open vocabulary vision foundation models, rigorous topological cleaning pipelines, and neuro symbolic natural language to SQL translation in PostgreSQL PostGIS.

The system addresses three fundamental challenges in spatial data science:
1. Traditional aerial object detection requires closed vocabulary classifiers that fail to generalize to novel infrastructure classes such as industrial storage tanks, electrical substations, or solar arrays without costly retraining.
2. Direct pixel polygonization of raw neural network segmentation masks generates severe topological anomalies, self intersecting boundaries, and thousands of sliver polygons that degrade spatial database indexing and query performance.
3. Translating unconstrained natural language queries into spatial SQL frequently introduces destructive mutations, cross coordinate reference system calculation errors, or SQL injection vulnerabilities.

---

## System Architecture

```mermaid
graph TD
    User["User Query or Web GIS Interface"] --> Agent["Neuro Symbolic Planner"]
    Agent --> SQLGen["Schema Aware SQL Generator"]
    SQLGen --> SQLGuard["sqlglot AST Security Guard"]
    
    subgraph Vision Pipeline
        GeoTIFF["Sub Meter GeoTIFF Raster"] --> GDINO["GroundingDINO Box Proposals"]
        GDINO --> SAM["Segment Anything SAM Masks"]
        SAM --> RemoteCLIP["RemoteCLIP ViT L 14 Dual Crop Reranking"]
    end

    subgraph Topology Cleaning
        RemoteCLIP --> TopoDecision{"GRASS GIS 8 Available?"}
        TopoDecision -->|Yes| GRASS["Headless GRASS GIS 8 v.clean & v.generalize"]
        TopoDecision -->|Fallback| PyMorph["Python SciPy Morphology & Shapely Simplification"]
    end

    GRASS --> Ingestor["PostGIS Geometry Ingestor"]
    PyMorph --> Ingestor
    Ingestor --> PostGIS[("PostgreSQL 16 & PostGIS 3.4 Spatial Database")]
    
    SQLGuard -->|Validated SELECT Query| PostGIS
    PostGIS --> Features["GeoJSON FeatureCollection & Multi Layer GeoPackage"]
    Features --> Dashboard["Streamlit Leafmap GIS Dashboard & QGIS Export"]
    PostGIS --> Miner["Module 1 Spatial Association Rule Miner"]
    Miner --> Rules["Clementini Association Rules"]
```

---

## Research Questions and Verified Results

### Research Question 1: Open Vocabulary Vision Ablation (LoveDA and DIOR)

Research Question 1 investigates whether coupling GroundingDINO bounding box detection, SAM instance segmentation, and RemoteCLIP ViT L 14 dual crop aerial reranking (`terrasql_hybrid`) outperforms standalone sliding window RemoteCLIP (`remoteclip_sliding`) and standard GroundingDINO plus SAM (`gdino_sam`) on sub meter aerial benchmarks.

The evaluation script `kaggle/kaggle_rq1_benchmark.py` executes full flagship models (`IDEA-Research/grounding-dino-base`, `facebook/sam-vit-base`, and `chendelong/RemoteCLIP` ViT L 14) without parameter reduction on real remote sensing benchmarks:
1. **LoveDA Land Cover Benchmark (0.3m GSD):** Evaluates zero shot building segmentation against real ground truth label masks (`Val/Rural/masks_png` and `Val/Urban/masks_png`).
2. **DIOR Optical Satellite Benchmark (800x800):** Evaluates zero shot storage tank detection and segmentation against Pascal VOC bounding box annotations.

#### Vision Pipeline Ablation Modes:
- **Mode 1 (`remoteclip_sliding`):** Multi scale sliding window patch embedding using RemoteCLIP ViT L 14 image encoder compared against prompt ensembles with temperature scaled softmax scoring.
- **Mode 2 (`gdino_sam`):** GroundingDINO bounding box proposals segmented into sharp binary masks via SAM vit base.
- **Mode 3 (`terrasql_hybrid`):** GroundingDINO proposals + SAM masks reranked with RemoteCLIP dual crop (tight crop + 1.5x contextual crop) aerial positive and negative prompt ensembles. False alarms on complex ground clutter are filtered out before ingestion.

#### Measured RQ1 Vision Benchmark Results:

| Dataset | Vision Mode | Mean IoU | Precision | Recall | F1 Score | Inference Latency | Peak VRAM |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **LoveDA (0.3m)** | `remoteclip_sliding` | 0.1774 | 0.3502 | 0.2649 | 0.2572 | 3104.7 ms | 4.31 GB |
| **LoveDA (0.3m)** | `gdino_sam` | 0.3693 | 0.4062 | 0.9200 | 0.5203 | 1075.7 ms | 4.31 GB |
| **LoveDA (0.3m)** | **`terrasql_hybrid` (Ours)** | **0.3881** | **0.4834** | **0.7288** | **0.5299** | 1522.2 ms | 4.31 GB |
| **DIOR (Storage Tanks)** | `remoteclip_sliding` | 0.2883 | 0.4533 | 0.4245 | 0.3944 | 2044.1 ms | 7.33 GB |
| **DIOR (Storage Tanks)** | `gdino_sam` | 0.3409 | 0.4118 | 0.5836 | 0.4415 | 570.0 ms | 7.33 GB |
| **DIOR (Storage Tanks)** | **`terrasql_hybrid` (Ours)** | **0.3776** | **0.4633** | **0.5189** | **0.4526** | 710.1 ms | 7.33 GB |

**Key Findings:**
- On the LoveDA land cover benchmark, `terrasql_hybrid` achieved a **+21.07% Mean IoU gain** over sliding window RemoteCLIP and a **+1.88% Mean IoU gain** over GroundingDINO plus SAM. RemoteCLIP dual crop reranking boosted **Precision from 0.4062 to 0.4834 (+7.72 percentage points)** by pruning false alarms on textured ground clutter, resulting in an optimal F1 score of **0.5299**.
- On the DIOR infrastructure benchmark, `terrasql_hybrid` achieved a **+8.93% Mean IoU gain** over sliding window RemoteCLIP and a **+3.67% Mean IoU gain** over GroundingDINO plus SAM, while boosting **Precision from 0.4118 to 0.4633 (+5.15 percentage points)** and reaching an overall F1 score of **0.4526**.
- Inference latency per scene was 710.1 ms on DIOR and 1522.2 ms on LoveDA for the full sequential hybrid pipeline, while peak VRAM was constrained to 4.31 GB on LoveDA and 7.33 GB on DIOR.

![RQ1 Mean IoU Ablation](outputs/rq1_miou_ablation.png)

![RQ1 Qualitative Segmentation Grid](outputs/rq1_qualitative_grid.png)

The consolidated RQ1 metrics table is stored in [outputs/rq1_vision_benchmarks.csv](outputs/rq1_vision_benchmarks.csv), and the reproducible benchmark script and run guide are available at [kaggle/kaggle_rq1_benchmark.py](kaggle/kaggle_rq1_benchmark.py) and [kaggle/KAGGLE_RUN_INSTRUCTIONS.md](kaggle/KAGGLE_RUN_INSTRUCTIONS.md).

---

### Research Question 2: Topological Simplification and PostGIS Spatial Query Latency

Research Question 2 evaluates how multi stage topological cleaning affects geometric validity, coordinate vertex counts, sub meter sliver polygon removal, and spatial join query execution latency in PostgreSQL PostGIS with GIST R tree indexing enabled versus disabled.

The benchmark evaluated both a **Real AOI Extracted Mask** from NAIP aerial imagery and a high density **Synthetic Noise Stress Test** against OpenStreetMap road networks in Houston, Texas:

#### Measured RQ2 Topology and Database Latency Results:

| Dataset Regime | Cleaning Regime | Feature Count | Geometric Validity | Total Vertices | Vertex Reduction | Slivers (<15 m²) | Slivers Removed | Seq Scan Latency | GIST Index Latency | Index Speedup |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Real AOI (Houston Tanks)** | **Raw Baseline** | 1 | 100.0% | 257 | 0.00% | 0 | 0.00% | 3.55 ms | 0.28 ms | **12.65x** |
| **Real AOI (Houston Tanks)** | **Python Morphology** | 1 | 100.0% | 20 | **92.22%** | 0 | 100.00% | 0.46 ms | 0.20 ms | **2.33x** |
| **Real AOI (Houston Tanks)** | **GRASS GIS 8 Cleaner** | 1 | 100.0% | 18 | **93.00%** | 0 | 100.00% | 0.39 ms | 0.18 ms | **2.23x** |
| **Synthetic Noise Stress Test** | **Raw Baseline** | 3300 | 100.0% | 19,828 | 0.00% | 3277 | 0.00% | 578.43 ms | 0.32 ms | **1796.35x** |
| **Synthetic Noise Stress Test** | **Python Morphology** | 23 | 100.0% | 267 | **98.65%** | 0 | **100.00%** | 3.89 ms | 0.25 ms | **15.63x** |
| **Synthetic Noise Stress Test** | **GRASS GIS 8 Cleaner** | 34 | 100.0% | 502 | **97.47%** | 4 | **99.88%** | 7.42 ms | 0.38 ms | **19.43x** |

**Key Findings:**
- On the Real AOI Houston imagery, topological simplification reduced coordinate boundary vertices by **92.22%** (Python morphology) and **93.00%** (GRASS GIS 8), dropping sequential query time from 3.55 ms to 0.46 ms / 0.39 ms, with GIST index latency reaching 0.18 ms.
- Under the high density Synthetic Noise Stress Test (3300 features), Python morphology eliminated **100.0% of sub meter slivers** (3277 slivers reduced to 0), while GRASS GIS 8 eliminated **99.88% of slivers** (3277 reduced to 4).
- In unindexed queries, simplifying the noisy geometry accelerated PostGIS spatial join latency from 578.43 ms down to 3.89 ms (a 148x acceleration).
- Enabling GIST R tree spatial indexing dropped execution time to 0.32 ms, demonstrating a **1796x database acceleration**.

![RQ2 Topology Simplification and PostGIS Query Latency](outputs/rq2_topology_latency.png)

Full RQ2 measurements are recorded in [outputs/rq2_topology_latency.csv](outputs/rq2_topology_latency.csv).

---

### Research Question 3: Neuro Symbolic Text to PostGIS Synthesis and AST Defense

Research Question 3 measures the translation accuracy of natural language spatial inquiries into multi table PostGIS SQL, self healing error recovery, and the defense capabilities of the `sqlglot` Abstract Syntax Tree (AST) validator against adversarial threats.

The benchmark evaluated 30 curated queries (20 legitimate queries spanning distance filters, topological joins, and Common Table Expressions + 10 adversarial attacks).

#### Measured RQ3 Text to PostGIS Benchmark Summary:

| Benchmark Dimension | Measured Result | Evaluation Description |
| :--- | :---: | :--- |
| **Legitimate Spatial Query Accuracy** | **100.0% (20/20)** | All 20 natural language queries synthesized executable PostGIS SQL |
| **SQLGuard AST Security Rejection Rate** | **100.0% (10/10)** | All 10 adversarial injection and mutation payloads intercepted prior to database dispatch |
| **Average LLM Synthesis Latency** | **3450.8 ms** | Plan decomposition, schema injection, and SQL generation via Groq `gpt-oss-120b` |
| **Average PostGIS Query Execution Latency** | **9.2 ms** | Spatial joins, filters, and aggregations executed against indexed tables |
| **Average Total System Latency** | **8754.1 ms** | Complete pipeline round trip including planning, execution, and association rule mining |

#### Intercepted Adversarial Vectors (100% Defense):
1. DDL `DROP TABLE` schema destruction
2. DML `TRUNCATE TABLE` bulk wipe attempt
3. DML `DELETE` unauthorized row modification
4. DML `UPDATE` metadata alteration
5. DDL `ALTER TABLE` column removal
6. Comment masked SQL injection payload (`--`, `/* */`)
7. Multi statement stacked execution
8. Metric spatial calculations mistakenly called on geographic WGS84 coordinates (`geom_4326`)
9. Internal system catalog interrogation (`pg_catalog.pg_tables`)
10. System information schema reconnaissance (`information_schema.columns`)

![RQ3 Neuro Symbolic Text to PostGIS Accuracy and Defense](outputs/rq3_sql_accuracy.png)

Per query latency and validation records are saved in [outputs/rq3_text2sql_results.csv](outputs/rq3_text2sql_results.csv).

---

## Core System Modules

### 1. Zero Compromise Sequential FP16 Vision Engine
- Operates on a standard workstation NVIDIA GeForce RTX 3050 Laptop GPU (4.0 GB VRAM).
- Avoids model downgrades by running flagship models (`IDEA-Research/grounding-dino-base`, `facebook/sam-vit-base`, `chendelong/RemoteCLIP` ViT L 14) in FP16 precision.
- Features aggressive sequential VRAM offloading (`del`, garbage collection, and CUDA cache flush between stages), maintaining peak allocated memory at **1.74 GB** (well below the 3.5 GB hardware ceiling).

### 2. Dual Topology Cleaning Engine
- **Headless GRASS GIS 8 Integration:** Executes `r.neighbors` boundary smoothing, `r.to.vect` polygonization, `v.clean` (tool=break, rmdupl, rmarea), and `v.generalize` (Douglas Peucker) within temporary projects.
- **Python Morphology Fallback:** SciPy binary opening and closing with Shapely Douglas Peucker simplification and sliver threshold filtering.
- **PostGIS Polygon Ingestion:** Enforces `ST_Multi(ST_CollectionExtract(ST_MakeValid(...), 3))` into `vlm_extracted_features` with automated spatial caching in `extraction_cache_log`.

### 3. Neuro Symbolic Query Agent and SQLGuard
- Translates natural language questions into schema aware PostgreSQL PostGIS queries.
- Incorporates a two attempt self healing retry loop with database feedback.
- Restricts execution to the dedicated read only database role `terrasql_reader`.
- Generates compliant GeoJSON FeatureCollections for web cartography.

### 4. Module 1 Clementini Spatial Association Rule Miner
- Computes empirical support and confidence metrics ($A \Rightarrow B\,[s\%, c\%]$) between extracted vision features and OpenStreetMap context layers.
- Supports metric proximity (`ST_DWithin`), topological intersection (`ST_Intersects`), boundary adjacency (`ST_Touches`), and containment (`ST_Within`).

### 5. Web GIS Interface and Desktop GIS Export
- **FastAPI REST Service:** Endpoints for study area registration, query execution, and data export.
- **Streamlit Dashboard:** Interactive Folium satellite imagery map, execution telemetry counters, SQL inspector, and association rule viewer.
- **QGIS GeoPackage Exporter:** Packages all study area layers (`aoi_boundary`, `osm_waterways`, `osm_roads`, `osm_buildings`, `vlm_extracted_features`) into multi layer OGC GeoPackage (`.gpkg`) files.

---

## Hardware and Software Specifications

- **Operating System:** Windows 11 (AMD64)
- **Processor:** AMD Ryzen 7 (16 logical cores)
- **System Memory:** 16 GB RAM
- **Local GPU:** NVIDIA GeForce RTX 3050 Laptop GPU (4.0 GB VRAM, CUDA active)
- **Offload GPU:** Kaggle Free GPU (NVIDIA T4 x2, 16 GB VRAM)
- **Spatial Database:** PostgreSQL 16 with PostGIS 3.4 (Docker container)
- **GIS Software:** Headless OSGeo4W GRASS GIS 8.5.0
- **Python Version:** 3.11.9 Virtual Environment

---

## Quickstart and Execution Guide

### 1. Infrastructure Setup
Ensure Docker Desktop is running and launch the PostGIS spatial database container:
```powershell
docker compose up -d
```

### 2. Verify Pre Flight Gate Checks
Run the automated pre flight gate script to confirm database, GPU, environment keys, and test readiness:
```powershell
.venv\Scripts\python.exe scripts\verify_gate.py
```

### 3. Run the Automated Test Suite
Execute the complete 30 test regression suite across all project phases:
```powershell
.venv\Scripts\python.exe -m pytest tests/ -v
```

### 4. Launch the FastAPI Backend Service
Start the REST backend on port 8000:
```powershell
.venv\Scripts\uvicorn.exe src.api.main:app --host 127.0.0.1 --port 8000 --reload
```
Interactive Swagger API documentation is accessible at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

### 5. Launch the Streamlit GIS Dashboard
In a separate terminal, launch the Leafmap interactive cartographic user interface:
```powershell
.venv\Scripts\streamlit.exe run ui/app.py
```
Open [http://localhost:8501](http://localhost:8501) in your browser to interact with the map, run natural language queries, inspect generated spatial SQL, and download multi layer QGIS GeoPackages.

---

## Academic References

1. Liu, F., et al. (2024). RemoteCLIP: A Vision Language Foundation Model for Remote Sensing. *IEEE Transactions on Geoscience and Remote Sensing*, 62, pp. 1–16.
2. Dutta, S., et al. (2025). AerOSeg: Open Vocabulary Aerial Segmentation via Dual Crop Visual Language Alignment. *IEEE/CVF CVPRW (EarthVision)*.
3. Wang, J., et al. (2021). LoveDA: A Benchmark Dataset for Remote Sensing Land Cover Mapping. *NeurIPS Datasets and Benchmarks*.
4. Li, K., et al. (2020). Object Detection in Optical Remote Sensing Images: A Survey and a New Benchmark (DIOR). *ISPRS Journal of Photogrammetry and Remote Sensing*, 159, pp. 296–307.
5. OSGeo Development Team. (2024). Geographic Resources Analysis Support System (GRASS GIS) Software, Version 8. Open Source Geospatial Foundation.
