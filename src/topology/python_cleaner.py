from __future__ import annotations
from typing import List, Dict, Any, Tuple
import numpy as np
import rasterio
from rasterio.features import shapes
from scipy.ndimage import binary_opening, binary_closing
from shapely.geometry import shape, Polygon, MultiPolygon, GeometryCollection
from shapely.validation import make_valid


def count_vertices(geom: Polygon | MultiPolygon | GeometryCollection) -> int:
    """Calculate the total number of coordinate vertices in a Shapely geometry."""
    if geom.is_empty:
        return 0
    if isinstance(geom, Polygon):
        return len(geom.exterior.coords) + sum(len(ring.coords) for ring in geom.interiors)
    elif isinstance(geom, MultiPolygon):
        return sum(count_vertices(p) for p in geom.geoms)
    elif isinstance(geom, GeometryCollection):
        return sum(count_vertices(g) for g in geom.geoms if isinstance(g, (Polygon, MultiPolygon)))
    return 0


class PythonTopologyCleaner:
    """Python SciPy Morphological and Shapely topology cleaner.
    
    Supports two evaluation modes:
      1. 'raw': Direct pixel polygonization without filtering (baseline).
      2. 'python_morph': Binary morphological opening and closing, make_valid repair,
         sliver removal (area < min_area_sqm), and Douglas-Peucker simplification.
    """

    @classmethod
    def clean_mask(
        cls,
        mask: np.ndarray,
        transform: rasterio.Affine,
        mode: str = "python_morph",
        min_area_sqm: float = 15.0,
        simplify_tol: float = 1.0,
    ) -> List[Dict[str, Any]]:
        """Clean a binary raster mask and return vector polygons."""
        bool_mask = mask > 0
        if not np.any(bool_mask):
            return []

        if mode == "raw":
            return cls._clean_raw(bool_mask, transform)
        elif mode == "python_morph":
            return cls._clean_morph(bool_mask, transform, min_area_sqm, simplify_tol)
        else:
            raise ValueError(f"Unknown topology cleaning mode: '{mode}' (expected 'raw' or 'python_morph')")

    @classmethod
    def _clean_raw(
        cls,
        mask: np.ndarray,
        transform: rasterio.Affine,
    ) -> List[Dict[str, Any]]:
        """Raw pixel polygonization baseline."""
        results: List[Dict[str, Any]] = []
        uint_mask = mask.astype(np.uint8)

        for geom_dict, val in shapes(uint_mask, mask=mask, transform=transform):
            if val == 0:
                continue
            geom = shape(geom_dict)
            if geom.is_empty:
                continue

            results.append({
                "geometry": geom,
                "area_sqm": float(geom.area),
                "vertex_count": count_vertices(geom),
                "is_valid": bool(geom.is_valid),
            })
        return results

    @classmethod
    def _clean_morph(
        cls,
        mask: np.ndarray,
        transform: rasterio.Affine,
        min_area_sqm: float = 15.0,
        simplify_tol: float = 1.0,
    ) -> List[Dict[str, Any]]:
        """Cleaned vectorization with morphological filtering and Shapely repair."""
        # 1. Morphological filtering to eliminate isolated single-pixel noise and close micro-pinholes
        structure = np.ones((3, 3), dtype=bool)
        morphed = binary_opening(mask, structure=structure)
        morphed = binary_closing(morphed, structure=structure)

        if not np.any(morphed):
            return []

        uint_mask = morphed.astype(np.uint8)
        results: List[Dict[str, Any]] = []

        for geom_dict, val in shapes(uint_mask, mask=morphed, transform=transform):
            if val == 0:
                continue
            geom = shape(geom_dict)
            if geom.is_empty:
                continue

            # 2. Repair topology if self-intersecting or invalid
            if not geom.is_valid:
                geom = make_valid(geom)

            # Extract polygonal components if make_valid generated a collection
            polygons: List[Polygon] = []
            if isinstance(geom, Polygon):
                polygons.append(geom)
            elif isinstance(geom, MultiPolygon):
                polygons.extend(geom.geoms)
            elif isinstance(geom, GeometryCollection):
                for sub_g in geom.geoms:
                    if isinstance(sub_g, Polygon):
                        polygons.append(sub_g)
                    elif isinstance(sub_g, MultiPolygon):
                        polygons.extend(sub_g.geoms)

            for poly in polygons:
                if poly.is_empty:
                    continue

                # 3. Sliver polygon removal
                if poly.area < min_area_sqm:
                    continue

                # 4. Douglas-Peucker vertex reduction preserving topology
                if simplify_tol > 0:
                    simplified = poly.simplify(simplify_tol, preserve_topology=True)
                    if not simplified.is_empty and simplified.is_valid and simplified.area >= min_area_sqm:
                        poly = simplified

                if not poly.is_valid:
                    poly = make_valid(poly)

                results.append({
                    "geometry": poly,
                    "area_sqm": float(poly.area),
                    "vertex_count": count_vertices(poly),
                    "is_valid": bool(poly.is_valid),
                })

        return results
