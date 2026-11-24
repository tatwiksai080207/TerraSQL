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
