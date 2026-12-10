from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from src.api.deps import record_audit_log
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_optional_user
from src.spatial.advanced_ops import run_advanced_spatial_operation
from src.spatial.vector_ops import SpatialAnalysisValidationError, run_vector_spatial_operation

router = APIRouter(prefix="/api/v2/analysis", tags=["GIS Spatial Analysis"])

VECTOR_OPERATIONS = {
    "buffer",
    "intersection",
    "union",
    "difference",
    "clip",
    "dissolve",
    "spatial_join",
    "within",
    "contains",
    "overlaps",
    "touches",
    "nearest_neighbor",
    "distance",
    "area",
    "perimeter",
    "centroid",
    "bbox",
    "filter",
    "density",
    "heatmap",
    "clustering",
}

ADVANCED_OPERATIONS = {
    "terrain_slope",
    "terrain_aspect",
    "viewshed",
    "line_of_sight",
    "shortest_path",
    "service_area",
    "zonal_statistics",
    "multi_criteria_suitability",
}


class SpatialAnalysisRunRequest(BaseModel):
    aoi_id: str
    operation: str
    source_layer: str = "vlm_extracted_features"
    target_layer: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    save_as_layer: Optional[str] = Field(default=None, max_length=120)


@router.get("/catalog")
def list_spatial_analysis_catalog() -> Dict[str, List[Dict[str, str]]]:
    """List supported vector, network, terrain, and multi-criteria GIS operations with prerequisites."""
    return {
        "vector_operations": [
            {"id": "buffer", "label": "Metric UTM Buffer", "requires_target": "no"},
            {"id": "intersection", "label": "Layer Intersection", "requires_target": "yes"},
            {"id": "union", "label": "Geometry Union", "requires_target": "yes"},
            {"id": "difference", "label": "Symmetrical/Set Difference", "requires_target": "yes"},
            {"id": "clip", "label": "Clip by Mask Layer", "requires_target": "yes"},
            {"id": "dissolve", "label": "Dissolve Geometries", "requires_target": "no"},
            {"id": "spatial_join", "label": "Spatial Proximity Join", "requires_target": "yes"},
            {"id": "within", "label": "Clementini ST_Within", "requires_target": "yes"},
            {"id": "contains", "label": "Clementini ST_Contains", "requires_target": "yes"},
            {"id": "overlaps", "label": "Clementini ST_Overlaps", "requires_target": "yes"},
            {"id": "touches", "label": "Clementini ST_Touches", "requires_target": "yes"},
            {"id": "nearest_neighbor", "label": "Nearest Neighbor Distance", "requires_target": "yes"},
            {"id": "area", "label": "UTM Area & Perimeter", "requires_target": "no"},
            {"id": "centroid", "label": "Feature Centroids", "requires_target": "no"},
            {"id": "bbox", "label": "Feature Bounding Envelopes", "requires_target": "no"},
            {"id": "clustering", "label": "ST_ClusterDBSCAN Spatial Clusters", "requires_target": "no"},
        ],
        "advanced_operations": [
            {"id": "shortest_path", "label": "OSM Road Shortest Path", "prerequisite": "osm_roads network"},
            {"id": "service_area", "label": "Road Network Service Area", "prerequisite": "osm_roads network"},
            {"id": "zonal_statistics", "label": "Raster Zonal Statistics", "prerequisite": "AOI GeoTIFF"},
            {"id": "multi_criteria_suitability", "label": "Multi-Criteria Suitability Grid", "prerequisite": "OSM context"},
            {"id": "terrain_slope", "label": "Terrain Slope (Degrees)", "prerequisite": "DEM GeoTIFF"},
            {"id": "terrain_aspect", "label": "Terrain Aspect (Azimuth)", "prerequisite": "DEM GeoTIFF"},
            {"id": "viewshed", "label": "Ray-Traced Viewshed", "prerequisite": "DEM GeoTIFF"},
            {"id": "line_of_sight", "label": "Line of Sight Visibility", "prerequisite": "DEM GeoTIFF"},
        ],
    }


@router.post("/run")
def execute_spatial_analysis(
    payload: SpatialAnalysisRunRequest,
    request: Request,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Run real metric PostGIS, GRASS, NetworkX, or Rasterio spatial analysis."""
    check_aoi_access(payload.aoi_id, user, require_write=bool(payload.save_as_layer))
    op = payload.operation.strip().lower()

    try:
        if op in VECTOR_OPERATIONS:
            res = run_vector_spatial_operation(
                aoi_id=payload.aoi_id,
                operation=op,
                source_layer=payload.source_layer,
                target_layer=payload.target_layer,
                params=payload.params,
                save_as_layer=payload.save_as_layer,
                user_id=user.id if user else None,
            )
        elif op in ADVANCED_OPERATIONS:
            if "dem_path" in payload.params:
                raise SpatialAnalysisValidationError("Use a DEM registered to the AOI instead of a filesystem path.")
            res = run_advanced_spatial_operation(
                aoi_id=payload.aoi_id,
                operation=op,
                params={**payload.params, "zone_layer": payload.source_layer},
                save_as_layer=payload.save_as_layer,
                user_id=user.id if user else None,
            )
        else:
            raise HTTPException(status_code=400, detail=f"Unknown spatial operation '{payload.operation}'.")
    except SpatialAnalysisValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record_audit_log(
        action=f"analysis.{op}",
        user_id=user.id if user else None,
        aoi_id=payload.aoi_id,
        detail=f"src={payload.source_layer}, saved={res.get('saved_layer_id')}",
        request=request,
    )
    return res
