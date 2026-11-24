"""Standalone GRASS GIS worker script executed within a temporary GRASS location.

Invoked via:
  grass --tmp-project EPSG:<utm_epsg> --exec python grass_worker_script.py <mask_tif> <out_gpkg> <min_area> <simplify_tol>
"""

from __future__ import annotations
import sys
from pathlib import Path
import geopandas as gpd
import grass.script as gs


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: grass_worker_script.py <mask_tif> <out_gpkg> [min_area] [simplify_tol]")
        sys.exit(1)

    mask_tif = str(Path(sys.argv[1]).resolve())
    out_gpkg = str(Path(sys.argv[2]).resolve())
    min_area = float(sys.argv[3]) if len(sys.argv) > 3 else 15.0
    simplify_tol = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0

    print(f"[GRASS Worker] Processing: {mask_tif} -> {out_gpkg} (min_area={min_area}, tol={simplify_tol})")

    # 1. Import raster mask overriding projection check (already in matching temporary project)
    gs.run_command("r.in.gdal", input=mask_tif, output="raw_mask", flags="o", overwrite=True)

    # 2. Set computational region to match raster extent and resolution
    gs.run_command("g.region", raster="raw_mask")

    # 3. Mapcalc: ensure positive mask pixels are 1 and background is null
    gs.mapcalc("clean_mask = if(raw_mask > 0, 1, null())", overwrite=True)

    # 4. Spatial modal filtering (removes 1px speckles and jagged staircases)
    gs.run_command(
        "r.neighbors",
        input="clean_mask",
        output="filtered_mask",
        method="mode",
        size=3,
        overwrite=True,
    )

    # 5. Convert raster to vector area polygons with boundary smoothing (-s flag)
    gs.run_command(
        "r.to.vect",
        input="filtered_mask",
        output="vect_raw",
        type="area",
        flags="s",
        overwrite=True,
    )

    # 6. Topological cleaning: break self-intersections, remove duplicates, remove slivers (rmarea)
    gs.run_command(
        "v.clean",
        input="vect_raw",
        output="vect_clean",
        tool=["break", "rmdupl", "rmarea"],
        threshold=[0, 0, min_area],
        overwrite=True,
    )

    # 7. Douglas-Peucker generalization to reduce unnecessary vertices
    gs.run_command(
        "v.generalize",
        input="vect_clean",
        output="vect_final",
        method="douglas",
        threshold=simplify_tol,
        overwrite=True,
    )

    # 8. Export vector features to GeoPackage
    Path(out_gpkg).parent.mkdir(parents=True, exist_ok=True)
    gs.run_command(
        "v.out.ogr",
        input="vect_final",
        output=out_gpkg,
        format="GPKG",
        type="area",
        flags="m",
        overwrite=True,
    )

    print(f"[GRASS Worker] Successfully exported cleaned vector features to {out_gpkg}")


if __name__ == "__main__":
    main()
