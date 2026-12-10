# TerraSQL 2.0 GIS, GRASS, Spatial Analysis, and Exports Correctness Audit

All measurements captured directly in [step4_ai_grass_gis_audit.json](file:///c:/Projects/GIS/docs/audit/evidence/step4_ai_grass_gis_audit.json) against real GRASS GIS `8.5.0`, Southern Hemisphere UTM `EPSG:32756` analytical fixtures, synthetic DEM rasters, and reopened exported files.

## 1. Headless GRASS GIS 8.5 Execution vs Python Morphology

Executed on the real uncached 4 tank raster mask (`houston_real_crop_storage_tank_mask.tif`, `EPSG:32615`):

| Engine | Binary Used | Observed Engine Label | Features | Valid Geometries | Total Vertices | Total Area ($m^2$) | Execution Time |
|---|---|---|---:|:---:|---:|---:|---:|
| Raw Contour Baseline | Python rasterio | `raw` | 5 | 5/5 | 1153 | 12278.11 | < 0.1 s |
| Python Morphological Cleaner | `PythonTopologyCleaner` | `python_morph` | 4 | 4/4 | 101 | 12264.43 | < 0.1 s |
| **Headless GRASS GIS 8.5** | `OSGeo4W\bin\grass85.bat` | **`grass_gis_8`** | **4** | **4/4** | **91** | **12851.52** | **8.396 s** |
| Missing Binary Fallback Test | `nonexistent_grass_999` | `python_morph_fallback` | 4 | 4/4 | 101 | 12264.43 | < 0.1 s |

- **Audit Conclusion:** Real headless GRASS `r.in.gdal -> g.region -> r.mapcalc -> r.neighbors -> r.to.vect -> v.clean (break,rmdupl,rmarea) -> v.generalize -> v.out.ogr` executes end to end on Windows without hardcoded user paths, reduces vertices from `1153` to `91` (`92.1%`), and falls back cleanly when binary is missing. However, ingestion/cache layers (`detection_service.py`, `orchestrator.py`, `postgis_ingestor.py`) still need explicit labeling fixes so fallback results are never persisted under `'grass'` cleaning mode.

## 2. Southern Hemisphere CRS & Controlled Geometry Math (`EPSG:32756`)

Verified independently against controlled hand calculated rectangles (`100m x 50m = 5000 m^2`, `50m x 50m = 2500 m^2`), touching building (`40m x 50m = 2000 m^2`), collinear access roads (`150m + 100m = 250m`), and a planar ramp DEM (`1m` rise per `10m` Easting -> exact expected slope $\arctan(0.1) = 5.71^\circ$):

| Check | Expected Analytical Value | Observed TerraSQL Result | Status |
|---|---|---|---|
| `get_utm_epsg(151.2093, -33.8688)` | `32756` (Southern Hemisphere) | `32756` | VERIFIED |
| Polygon A & B `area` / `perimeter` | `5000.0 m^2` (`300.0 m`), `2500.0 m^2` | `[5000.0, 2500.0]`, `300.0 m` | VERIFIED |
| `dissolve` (`A union B`) | `7500.0 m^2`, `500.0 m` | `7500.0 m^2`, `500.0 m` | VERIFIED |
| `union` (`Tanks + Building`) | `9500.0 m^2` | `9500.0 m^2` | VERIFIED |
| `touches` / `within` / `contains` / `overlaps` | `1` / `0` / `0` / `0` | `1` / `0` / `0` / `0` | VERIFIED |
| Rule Miner (`50m` vs `500m`) | `50.0%` conf (`1/2`, lift `3.0`) vs `100.0%` (`2/2`, lift `6.0`) | Exact match | VERIFIED |
| `terrain_slope` (`syd_dem.tif`) | `5.71 deg` (min/mean/max) | `5.71 / 5.71 / 5.71 deg` | VERIFIED |
| `terrain_aspect` (East rising ramp) | `270.0 deg` downslope West (`10..41m`) | `270.0 deg`, `min=10.0m, max=41.0m` | VERIFIED |
| `line_of_sight` (`obs=18m -> tgt=25m`) | `visible=True, blocked_near=None` | Exact match | VERIFIED |
| `shortest_path` (`250m` road network) | `250.0 m`, `2` segments | `250.0 m`, `2` segments | VERIFIED |
| `zonal_statistics` (`poly_a` on 10m DEM) | `50` pixels, `min=16, mean=20.5, max=25` | `pixel_count=50, min=16.0, mean=20.5, max=25.0` | VERIFIED |

## 3. Correctness Bugs Caught in Spatial Analysis & Exports

1. **`vector_ops.py:45` Raw WKB Binary Hex Leak in Table/GeoJSON:** `_resolve_layer_sql` returns `geom_utm` alongside `props` in `SELECT {cols_a}`, flooding every returned `rows[]` entry and GeoJSON feature `properties` with `"geom_utm": "01060000..."` hex strings!
2. **`vector_ops.py:225-233` Boundary Touch Zero Area Artifacts in `intersection`/`clip`:** Shared edge touching polygons produce `0.0 m^2` `LineString` intersections (`first_row.area_sqm: 0.0`).
3. **`advanced_ops.py:274-277` Collinear Network `service_area` Degeneracy:** When reachable road vertices are collinear (`3` nodes along a straight road), `.convex_hull` returns a zero area `LineString` (`area_sqm: 0.0`) instead of a buffered reachable network zone (`ST_Buffer(..., 25m)`).
4. **`advanced_ops.py:286, 304` `zonal_statistics` CRS & Layer Assumptions:** Unprojected GeoTIFF uploads cause silent `ValueError -> 0 rows`, and custom layers silently redirect to `osm_buildings`.
5. **`vector_ops.py:270, 284, 344` Predicate/Clustering Defects:** `DISTINCT ON (geom_utm)` uses bounding box equality; `max_dist` f string allows SQL error on `nan`/`inf`; `density`/`heatmap` return DBSCAN convex hulls rather than density grids and collapse `-1` noise into a giant hull.
6. **Reopened Export Inspection Results:** `GeoJSON`, `GeoPackage` (5 tables verified in SQLite), `Shapefile ZIP` (opened cleanly via GDAL), `Excel (.xlsx)` (verified `AOI_Summary` sheet), `GeoTIFF` (`3606x2981x3`, `EPSG:32615`), and `HTML`/`PDF` reports all reopened cleanly with matching counts and CRS. However, testing `XML` tags (`Oil & Gas <Test>` passes unless tag looks like `<b_tag>`) confirms `report_generator.py` should XML escape strings fed to ReportLab `Paragraph()`, and Shapefile column truncation (`class_labe`, `extraction`, etc.) is expected DBF 10 char behavior that should be documented.
