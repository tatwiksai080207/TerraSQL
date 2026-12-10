from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import geopandas as gpd
import openpyxl
from sqlalchemy import text

from db.connection import get_admin_engine, get_readonly_engine


class ExportError(ValueError):
    """Raised when requested layer, format, or raster data cannot be exported."""


def _load_layer_gdf(
    conn: Any,
    aoi_id: str,
    layer: str,
    feature_ids: Optional[List[int]] = None,
) -> gpd.GeoDataFrame:
    if layer == "vlm_extracted_features":
        sql = (
            "SELECT id, aoi_id, class_label, extraction_mode, cleaning_mode, confidence, "
            "remoteclip_prob, gdino_score, sam_iou, review_status, area_sqm, vertex_count, "
            "geom_4326 AS geometry FROM vlm_extracted_features WHERE aoi_id = %(aoi)s"
        )
        if feature_ids:
            ids_str = ",".join(str(int(x)) for x in feature_ids)
            sql += f" AND id IN ({ids_str})"
        return gpd.read_postgis(sql, conn, params={"aoi": aoi_id}, geom_col="geometry", crs="EPSG:4326")

    if layer == "aoi_boundary":
        return gpd.read_postgis(
            "SELECT aoi_id, name, utm_epsg, gsd_meters, bbox_4326 AS geometry FROM aois WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
    if layer == "osm_waterways":
        return gpd.read_postgis(
            "SELECT id, aoi_id, name, waterway_type, geom_4326 AS geometry FROM osm_waterways WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
    if layer == "osm_roads":
        return gpd.read_postgis(
            "SELECT id, aoi_id, name, highway_type, geom_4326 AS geometry FROM osm_roads WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
    if layer == "osm_buildings":
        return gpd.read_postgis(
            "SELECT id, aoi_id, name, building_type, area_sqm, geom_4326 AS geometry FROM osm_buildings WHERE aoi_id = %(aoi)s",
            conn,
            params={"aoi": aoi_id},
            geom_col="geometry",
            crs="EPSG:4326",
        )
    # Custom gis_layers id
    return gpd.read_postgis(
        "SELECT id, layer_id, operation_type, area_sqm, perimeter_m, geom_4326 AS geometry "
        "FROM spatial_analysis_features WHERE aoi_id = %(aoi)s AND layer_id = %(lid)s",
        conn,
        params={"aoi": aoi_id, "lid": layer},
        geom_col="geometry",
        crs="EPSG:4326",
    )


def export_aoi_data(
    aoi_id: str,
    fmt: str,
    layer: str = "vlm_extracted_features",
    feature_ids: Optional[List[int]] = None,
) -> Tuple[Path, str, str]:
    """Generate GeoJSON, GeoPackage, zipped Shapefile, KML, CSV, Excel (.xlsx), or GeoTIFF exports."""
    out_dir = Path(tempfile.mkdtemp(prefix="terrasql_exp_"))
    try:
        return _write_export(aoi_id, fmt, layer, feature_ids, out_dir)
    except Exception:
        shutil.rmtree(out_dir)
        raise


def _write_export(
    aoi_id: str,
    fmt: str,
    layer: str,
    feature_ids: Optional[List[int]],
    out_dir: Path,
) -> Tuple[Path, str, str]:
    f = (fmt or "").strip().lower()
    ro = get_readonly_engine()

    with ro.connect() as conn:
        aoi = conn.execute(
            text("SELECT aoi_id, name, utm_epsg, raster_path, gsd_meters FROM aois WHERE aoi_id = :aoi;"),
            {"aoi": aoi_id},
        ).fetchone()
        if not aoi:
            raise ExportError(f"AOI '{aoi_id}' not found.")

        if f == "geotiff":
            if not aoi.raster_path or not Path(aoi.raster_path).exists():
                raise ExportError(f"AOI '{aoi_id}' has no GeoTIFF raster on disk to export.")
            src = Path(aoi.raster_path)
            dst = out_dir / f"{aoi_id}.tif"
            shutil.copy2(src, dst)
            return dst, f"{aoi_id}.tif", "image/tiff"

        if f == "gpkg":
            out_path = out_dir / f"{aoi_id}.gpkg"
            layers_to_write = (
                ["aoi_boundary", "vlm_extracted_features", "osm_waterways", "osm_roads", "osm_buildings"]
                if layer == "all"
                else [layer]
            )
            written = 0
            for lyr in layers_to_write:
                gdf = _load_layer_gdf(conn, aoi_id, lyr, feature_ids if lyr == "vlm_extracted_features" else None)
                if not gdf.empty:
                    gdf.to_file(out_path, layer=lyr, driver="GPKG")
                    written += 1
            if written == 0:
                raise ExportError(f"No features found to export for layer '{layer}' in '{aoi_id}'.")
            return out_path, f"{aoi_id}_{layer}.gpkg", "application/geopackage+sqlite3"

        target_layer = "vlm_extracted_features" if layer == "all" else layer
        gdf = _load_layer_gdf(conn, aoi_id, target_layer, feature_ids)
        if gdf.empty:
            raise ExportError(f"No features available in layer '{target_layer}' for AOI '{aoi_id}'.")

        if f == "geojson":
            out_path = out_dir / f"{aoi_id}_{target_layer}.geojson"
            out_path.write_text(gdf.to_json(), encoding="utf-8")
            return out_path, out_path.name, "application/geo+json"

        if f == "csv":
            out_path = out_dir / f"{aoi_id}_{target_layer}.csv"
            df = gdf.copy()
            df["geometry_wkt"] = df.geometry.apply(lambda g: g.wkt if g else "")
            df = df.drop(columns=["geometry"])
            df = df.map(
                lambda value: "'" + value
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                else value
            )
            df.to_csv(out_path, index=False)
            return out_path, out_path.name, "text/csv"

        if f in ("xlsx", "excel"):
            out_path = out_dir / f"{aoi_id}_terrasql_workbook.xlsx"
            wb = openpyxl.Workbook()
            ws_sum = wb.active
            ws_sum.title = "AOI_Summary"
            ws_sum.append(["AOI ID", "Name", "UTM EPSG", "GSD (m/px)", "Exported Layer", "Row Count"])
            ws_sum.append([aoi.aoi_id, aoi.name, aoi.utm_epsg, aoi.gsd_meters, target_layer, len(gdf)])

            ws_data = wb.create_sheet(title=target_layer[:30])
            df = gdf.copy()
            df["centroid_lon"] = df.geometry.apply(lambda g: round(g.centroid.x, 6) if g else None)
            df["centroid_lat"] = df.geometry.apply(lambda g: round(g.centroid.y, 6) if g else None)
            df = df.drop(columns=["geometry"])
            ws_data.append(list(df.columns))
            for _, row in df.iterrows():
                ws_data.append([None if v is None else (v.item() if hasattr(v, "item") else v) for v in row.tolist()])
            for worksheet in (ws_sum, ws_data):
                for row in worksheet.iter_rows():
                    for cell in row:
                        if cell.data_type == "f":
                            cell.data_type = "s"

            wb.save(out_path)
            return out_path, out_path.name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

        if f == "shapefile":
            shp_dir = out_dir / "shp"
            shp_dir.mkdir(parents=True, exist_ok=True)
            shp_path = shp_dir / f"{aoi_id}_{target_layer}.shp"
            # Shapefile column names max 10 chars; geopandas truncates gracefully
            gdf.to_file(shp_path, driver="ESRI Shapefile")
            zip_path = out_dir / f"{aoi_id}_{target_layer}_shapefile.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for p in shp_dir.iterdir():
                    zf.write(p, arcname=p.name)
            return zip_path, zip_path.name, "application/zip"

        if f == "kml":
            out_path = out_dir / f"{aoi_id}_{target_layer}.kml"
            gdf.to_file(out_path, driver="KML")
            return out_path, out_path.name, "application/vnd.google-earth.kml+xml"

    raise ExportError(f"Unsupported export format '{fmt}'.")
