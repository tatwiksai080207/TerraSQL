from __future__ import annotations
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Dict, Any, Optional
import geopandas as gpd
import rasterio

from src.config import settings
from src.topology.python_cleaner import PythonTopologyCleaner, count_vertices


class GrassTopologyCleaner:
    """Headless GRASS GIS 8 Topology Cleaning Engine.
    
    Executes r.neighbors -> r.to.vect -s -> v.clean (tool=break,rmdupl,rmarea) -> v.generalize (Douglas-Peucker)
    within an isolated temporary project.
    Falls back gracefully to Python morphological cleaning if GRASS CLI is unavailable.
    """

    def __init__(self, grass_bin: Optional[str] = None) -> None:
        if grass_bin is not None:
            self.grass_bin = grass_bin
        else:
            self.grass_bin = settings.resolved_grass_bin or shutil.which("grass")
        self._worker_path = Path(__file__).parent / "grass_worker_script.py"
        self.last_engine_used: str = "uninitialized"
        self.last_fallback_reason: Optional[str] = None

    def is_available(self) -> bool:
        """Check if the configured GRASS GIS binary is installed and executable."""
        if not self.grass_bin:
            return False
        try:
            res = subprocess.run(
                [self.grass_bin, "--version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
            )
            return res.returncode == 0
        except Exception:
            return False

    def clean_mask_geotiff(
        self,
        mask_tif_path: str | Path,
        out_gpkg_path: str | Path,
        utm_epsg: int,
        min_area: float = 15.0,
        simplify_tol: float = 1.0,
    ) -> List[Dict[str, Any]]:
        """Clean raster mask using headless GRASS GIS 8 with automatic Python fallback."""
        mask_tif_path = Path(mask_tif_path).resolve()
        out_gpkg_path = Path(out_gpkg_path).resolve()
        out_gpkg_path.parent.mkdir(parents=True, exist_ok=True)

        if not self.is_available():
            reason = f"GRASS GIS executable not available at '{self.grass_bin}'"
            print(f"[GrassCleaner] {reason}. Falling back to Python morphological cleaner.")
            self.last_engine_used = "python_morph_fallback"
            self.last_fallback_reason = reason
            return self._fallback_python_clean(mask_tif_path, out_gpkg_path, utm_epsg, min_area, simplify_tol, engine_tag="python_morph_fallback")

        # Build headless GRASS CLI invocation
        cmd = [
            str(self.grass_bin),
            "--tmp-project",
            f"EPSG:{utm_epsg}",
            "--exec",
            "python",
            str(self._worker_path),
            str(mask_tif_path),
            str(out_gpkg_path),
            str(min_area),
            str(simplify_tol),
        ]

        print(f"[GrassCleaner] Executing headless GRASS GIS: {' '.join(cmd)}")
        try:
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
            )
            if res.returncode != 0:
                reason = f"GRASS exit code {res.returncode}: {res.stderr.strip()[:240]}"
                print(f"[GrassCleaner] {reason}. Executing graceful fallback to Python morphology cleaner.")
                self.last_engine_used = "python_morph_fallback"
                self.last_fallback_reason = reason
                return self._fallback_python_clean(mask_tif_path, out_gpkg_path, utm_epsg, min_area, simplify_tol, engine_tag="python_morph_fallback")
        except Exception as e:
            reason = f"GRASS execution error: {e}"
            print(f"[GrassCleaner] {reason}. Executing graceful fallback.")
            self.last_engine_used = "python_morph_fallback"
            self.last_fallback_reason = reason
            return self._fallback_python_clean(mask_tif_path, out_gpkg_path, utm_epsg, min_area, simplify_tol, engine_tag="python_morph_fallback")

        # Parse exported GeoPackage
        if not out_gpkg_path.exists():
            print("[GrassCleaner] GPKG file not generated. Returning empty features.")
            self.last_engine_used = "grass_gis_8"
            self.last_fallback_reason = None
            return []

        try:
            gdf = gpd.read_file(out_gpkg_path)
            if gdf.empty:
                self.last_engine_used = "grass_gis_8"
                self.last_fallback_reason = None
                return []
            
            records: List[Dict[str, Any]] = []
            for _, row in gdf.iterrows():
                geom = row.geometry
                if geom is None or geom.is_empty:
                    continue
                records.append({
                    "geometry": geom,
                    "area_sqm": float(geom.area),
                    "vertex_count": count_vertices(geom),
                    "is_valid": bool(geom.is_valid),
                    "engine_used": "grass_gis_8",
                })
            self.last_engine_used = "grass_gis_8"
            self.last_fallback_reason = None
            return records
        except Exception as e:
            reason = f"Failed to read GRASS GeoPackage: {e}"
            print(f"[GrassCleaner] {reason}. Falling back to Python cleaner.")
            self.last_engine_used = "python_morph_fallback"
            self.last_fallback_reason = reason
            return self._fallback_python_clean(mask_tif_path, out_gpkg_path, utm_epsg, min_area, simplify_tol, engine_tag="python_morph_fallback")

    def _fallback_python_clean(
        self,
        mask_tif_path: Path,
        out_gpkg_path: Path,
        utm_epsg: int,
        min_area: float,
        simplify_tol: float,
        engine_tag: str = "python_morph_fallback",
    ) -> List[Dict[str, Any]]:
        """Fallback implementation using Python morphological filter and Shapely."""
        with rasterio.open(mask_tif_path) as src:
            mask = src.read(1)
            transform = src.transform

        cleaned_records = PythonTopologyCleaner.clean_mask(
            mask=mask,
            transform=transform,
            mode="python_morph",
            min_area_sqm=min_area,
            simplify_tol=simplify_tol,
        )
        for rec in cleaned_records:
            rec["engine_used"] = engine_tag

        if cleaned_records:
            geoms = [r["geometry"] for r in cleaned_records]
            gdf = gpd.GeoDataFrame(
                {"geometry": geoms, "area_sqm": [r["area_sqm"] for r in cleaned_records]},
                crs=f"EPSG:{utm_epsg}",
            )
            gdf.to_file(out_gpkg_path, driver="GPKG")
        return cleaned_records
