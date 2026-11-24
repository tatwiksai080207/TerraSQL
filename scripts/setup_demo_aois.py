"""
Script to set up, download, and ingest the two primary demo AOIs:
1. bengaluru_peenya (India, UTM 43N EPSG:32643) - Esri World Imagery TMS 0.3-0.6m
2. houston_tanks (USA, UTM 15N EPSG:32615) - Microsoft Planetary Computer NAIP 0.6m
"""
from __future__ import annotations
import sys
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).parent.parent.resolve()))

import geopandas as gpd
import rasterio
from shapely.geometry import box
from sqlalchemy import text
from src.config import settings
from db.connection import get_admin_engine, init_db
from src.ingestion.crs_utils import get_utm_epsg
from src.ingestion.tms_fetcher import fetch_tms_aoi
from src.ingestion.stac_fetcher import fetch_planetary_computer_naip
from src.ingestion.osm_loader import ingest_osm_layers

DEMO_AOIS = [
    {
        "aoi_id": "bengaluru_peenya",
        "name": "Bengaluru Peenya Industrial Area",
        "source_type": "esri_tms",
        "bbox_4326": (77.5100, 13.0250, 77.5220, 13.0350),  # (min_lon, min_lat, max_lon, max_lat)
        "utm_epsg": 32643,
        "fetcher": "tms",
    },
    {
        "aoi_id": "houston_tanks",
        "name": "Houston Ship Channel Industrial Storage Tanks",
        "source_type": "planetary_computer_naip",
        "bbox_4326": (-95.2150, 29.7200, -95.1950, 29.7350),
        "utm_epsg": 32615,
        "fetcher": "stac",
    },
]


def ingest_aoi_metadata(aoi_info: dict, raster_path: Path, gsd_meters: float) -> None:
    engine = get_admin_engine()
    min_lon, min_lat, max_lon, max_lat = aoi_info["bbox_4326"]
    utm_epsg = aoi_info["utm_epsg"]

    bbox_poly_4326 = box(min_lon, min_lat, max_lon, max_lat)
    bbox_poly_utm = gpd.GeoSeries([bbox_poly_4326], crs="EPSG:4326").to_crs(epsg=utm_epsg).iloc[0]

    with engine.begin() as conn:
        stmt = text(
            """
            INSERT INTO aois (aoi_id, name, source_type, raster_path, gsd_meters, utm_epsg, bbox_4326, bbox_utm)
            VALUES (:aoi_id, :name, :source_type, :raster_path, :gsd_meters, :utm_epsg,
                    ST_SetSRID(ST_GeomFromWKB(:wkb_4326), 4326),
                    ST_SetSRID(ST_GeomFromWKB(:wkb_utm), 0))
            ON CONFLICT (aoi_id) DO UPDATE SET
                name = EXCLUDED.name,
                source_type = EXCLUDED.source_type,
                raster_path = EXCLUDED.raster_path,
                gsd_meters = EXCLUDED.gsd_meters,
                utm_epsg = EXCLUDED.utm_epsg,
                bbox_4326 = EXCLUDED.bbox_4326,
                bbox_utm = EXCLUDED.bbox_utm;
            """
        )
        conn.execute(
            stmt,
            {
                "aoi_id": aoi_info["aoi_id"],
                "name": aoi_info["name"],
                "source_type": aoi_info["source_type"],
                "raster_path": str(raster_path.resolve()),
                "gsd_meters": gsd_meters,
                "utm_epsg": utm_epsg,
                "wkb_4326": bbox_poly_4326.wkb,
                "wkb_utm": bbox_poly_utm.wkb,
            },
        )


def setup_all_demo_aois() -> None:
    print("=================================================================", flush=True)
    print("           TERRASQL PHASE 1: DEMO AOI INGESTION PIPELINE         ", flush=True)
    print("=================================================================", flush=True)

    init_db()
    aois_dir = settings.DATA_DIR / "aois"
    aois_dir.mkdir(parents=True, exist_ok=True)

    for info in DEMO_AOIS:
        aoi_id = info["aoi_id"]
        bbox = info["bbox_4326"]
        utm_epsg = info["utm_epsg"]
        out_tif = aois_dir / f"{aoi_id}.tif"

        print(f"\nProcessing AOI: '{aoi_id}' ({info['name']})...", flush=True)
        print(f"  Target UTM: EPSG:{utm_epsg} | Bounding Box: {bbox}", flush=True)

        # 1. Fetch satellite raster
        if out_tif.exists() and out_tif.stat().st_size > 10000:
            print(f"  Raster already exists at: {out_tif}", flush=True)
        else:
            print(f"  Fetching satellite GeoTIFF via {info['fetcher']}...", flush=True)
            if info["fetcher"] == "tms":
                fetch_tms_aoi(
                    bbox_4326=bbox,
                    output_path=out_tif,
                    zoom=18,
                    target_epsg=utm_epsg,
                )
            else:
                fetch_planetary_computer_naip(
                    bbox_4326=bbox,
                    output_path=out_tif,
                    target_epsg=utm_epsg,
                )

        # Inspect raster properties
        with rasterio.open(out_tif) as src:
            res_x, res_y = abs(src.res[0]), abs(src.res[1])
            gsd = (res_x + res_y) / 2.0
            print(f"  GeoTIFF Verified: dimensions=({src.width}x{src.height}), GSD={gsd:.3f}m, CRS={src.crs}", flush=True)

        # 2. Ingest AOI metadata into PostGIS
        ingest_aoi_metadata(info, out_tif, gsd)
        print(f"  AOI metadata inserted into 'aois' table.", flush=True)

        # 3. Ingest OpenStreetMap vector layers
        print(f"  Fetching live OpenStreetMap vectors (waterways, roads, buildings)...", flush=True)
        osm_counts = ingest_osm_layers(aoi_id, bbox, utm_epsg)
        print(f"  OSM Ingestion Summary for '{aoi_id}':", flush=True)
        print(f"    - Waterways : {osm_counts['waterways']}", flush=True)
        print(f"    - Roads     : {osm_counts['roads']}", flush=True)
        print(f"    - Buildings : {osm_counts['buildings']}", flush=True)

    print("\n=================================================================", flush=True)
    print("[SUCCESS] ALL DEMO AOIS SUCCESSFULLY INGESTED INTO POSTGIS!", flush=True)
    print("=================================================================\n", flush=True)


if __name__ == "__main__":
    setup_all_demo_aois()
