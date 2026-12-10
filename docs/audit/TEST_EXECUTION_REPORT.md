# TerraSQL 2.0 Test Execution Report

Every suite listed below was executed directly after final code modifications and observed end to end without mocked shortcuts for external services where real services were online.

## Summary Results

| Suite / Command | Scope | Result | Duration | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `.venv\Scripts\python.exe -m pytest tests/ -v` | 13 backend and integration test modules including GPU/GRASS/PostGIS/Auth/SQLGuard/Privacy/Regression suite | **66 passed, 0 failed** | `135.08 s` | Includes BUG 13 collaborator email privacy test; zero leaked temp files or DB users afterward |
| `.venv\Scripts\python.exe docs/audit/evidence/run_api_security_audit.py` | OpenAPI (`62` paths), `terrasql_reader` privilege denial, `U1/U2` cross tenant isolation, `SQLGuard` AST exploits | **37 passed, 0 failed** | `< 35 s` | Verified cleanly against live database |
| `.venv\Scripts\python.exe scripts/validate_env.py` | Python, DB admin & reader, Redis, GPU VRAM, GRASS GIS 8.5, LLM key | **Passed** | `< 10 s` | Process local dev secret warning only when unset in `.env` |
| `npm test` (`vitest run` inside `frontend/`) | `apiClient`, `WorkspaceFoundation`, `GeometryAndMap` React tests | **7 passed (3 files)** | `14.51 s` | Executed after final UI edits |
| `tsc -b && vite build` (inside `frontend/`) | Strict TypeScript compilation and production Vite bundle + `dist/cesiumStatic/` asset flatten | **Exited 0** | `4.16 s` | `WorkspacePage` chunk `4.33 MB` (`1.16 MB` gzip) |
| `docker compose --profile fullstack up --build -d` | Full 6 container stack (`postgis`, `redis`, `api`, `worker_cpu`, `worker_gpu`, `frontend` Nginx on port `5173`) | **All 6 containers Up / Healthy** | `19 m 4 s` clean build | `terrasql_api` `/usr/bin/grass` verified; `terrasql_worker_gpu` verified `cuda_avail= True` (`torch 2.6.0+cu124`, RTX 3050) |
| `npx playwright test` (Docker Nginx `http://127.0.0.1:5173`) | 5 suite end to end flows covering Globe/Basemaps/Ion guard, Terra AI multi turn + Quick SQL, Global AOI modal + Spatial Buffer + Imagery guard, Auth/Projects/Settings Ion/Jobs, Analytics/Exports/HTML Report/Mobile | **5 passed (5 tests)** | `29.6 s` | Executed after final UI edits and frontend rebuild; temporary E2E rows cleaned afterward |
| `node audit_browser.mjs` (Docker Nginx `http://127.0.0.1:5173`, mode `docker_final`) | Headless Chrome audit across all routes, sidebar tabs, scene modes, basemaps, and 6 responsive viewports (`1536 .. 390`) | **`0` console errors, `0` page errors, `0` HTTP errors, `0` broken images** | `~65 s` | All viewports verified `horizontalOverflow: false` and `overlapToolbars: false` |
| Multi Region Uncached Live GPU AI Verification | Bengaluru crop (`warehouse`, `EPSG:32643`, GRASS GIS 8.5) + Port of Oakland STAC NAIP (`shipping container`, `EPSG:32610`, Docker `worker_cpu` + Python Morph) | **`16` Bengaluru polygons (`47.30 s`) + `48` Oakland polygons (`39.68 s`)** | `2 m 52 s` total | Peak `1784.6 MB` CUDA VRAM; `13` and `38` distinct confidence scores; all crops verified on disk; temp AOIs cleaned afterward |

## Environment Verification Notes

- **Verified Live Services:** PostgreSQL 16 + PostGIS `3.4.3`, Alembic revision `0003_sync_cache_imagery_ids`, Redis (`terrasql_redis`), Docker `terrasql_api` (`/usr/bin/grass`), Docker `terrasql_worker_cpu`, Docker `terrasql_worker_gpu` (`NVIDIA GeForce RTX 3050 Laptop GPU`), Docker `terrasql_frontend` (`nginx:1.27-alpine`), Groq LLM API, Planetary Computer STAC API, Nominatim OSM Geocoder, OpenStreetMap Overpass.
- **Historical Data Preservation:** Verified `houston_tanks` (`83` VLM storage tanks), `bengaluru_peenya` (`318` VLM industrial buildings), and all historical RQ1/RQ2/RQ3 artifacts (`outputs/`, `data/kaggle_outputs/`) remained completely intact.
