"""Upgrade TerraSQL 1.0 schema non destructively to TerraSQL 2.0 platform schema.

Revision ID: 0001_terrasql_2_platform
Revises:
Create Date: 2026-12-09
"""
from __future__ import annotations
import json
from alembic import op
import sqlalchemy as sa

from src.vision.cache_utils import compute_extraction_cache_hash, DEFAULT_MODEL_SIGNATURE

revision = "0001_terrasql_2_platform"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    # Ensure core PostGIS extension and base schema exist safely
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis;")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'terrasql_reader') THEN
                CREATE ROLE terrasql_reader LOGIN PASSWORD 'terrasql_readonly_pass';
            END IF;
        END
        $$;
        """
    )

    # 1. Platform user & authentication tables
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id              TEXT PRIMARY KEY,
            email           TEXT UNIQUE NOT NULL,
            username        TEXT UNIQUE NOT NULL,
            password_hash   TEXT NOT NULL,
            full_name       TEXT DEFAULT '',
            role            TEXT NOT NULL DEFAULT 'user',
            is_active       BOOLEAN NOT NULL DEFAULT TRUE,
            settings_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS projects (
            id              TEXT PRIMARY KEY,
            name            TEXT NOT NULL,
            description     TEXT DEFAULT '',
            owner_id        TEXT REFERENCES users(id) ON DELETE SET NULL,
            is_public_demo  BOOLEAN NOT NULL DEFAULT FALSE,
            default_aoi_id  TEXT,
            workspace_state JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS project_members (
            id              SERIAL PRIMARY KEY,
            project_id      TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            permission      TEXT NOT NULL DEFAULT 'viewer',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (project_id, user_id)
        );
        """
    )

    # 2. Ensure core spatial tables exist and evolve aois non destructively
    op.execute(
        """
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
        ALTER TABLE aois ADD COLUMN IF NOT EXISTS project_id TEXT;
        ALTER TABLE aois ADD COLUMN IF NOT EXISTS owner_id TEXT;
        ALTER TABLE aois ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'ready';
        ALTER TABLE aois ADD COLUMN IF NOT EXISTS ingestion_error TEXT;
        ALTER TABLE aois ADD COLUMN IF NOT EXISTS imagery_id TEXT;
        ALTER TABLE aois ADD COLUMN IF NOT EXISTS metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb;
        """
    )

    # 3. Imagery inventory table
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS imagery_assets (
            id              TEXT PRIMARY KEY,
            aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
            project_id      TEXT,
            provider        TEXT NOT NULL,
            collection_name TEXT DEFAULT '',
            item_id         TEXT DEFAULT '',
            acquired_at     TIMESTAMPTZ,
            cloud_cover     DOUBLE PRECISION,
            gsd_meters      DOUBLE PRECISION NOT NULL,
            band_names      JSONB NOT NULL DEFAULT '["R","G","B"]'::jsonb,
            crs_epsg        INTEGER NOT NULL,
            file_path       TEXT NOT NULL,
            bbox_4326       GEOMETRY(Polygon, 4326),
            metadata_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
            is_active       BOOLEAN NOT NULL DEFAULT TRUE,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_imagery_aoi ON imagery_assets (aoi_id);
        CREATE INDEX IF NOT EXISTS idx_imagery_bbox_4326 ON imagery_assets USING GIST (bbox_4326);
        """
    )

    # 4. Evolve vlm_extracted_features non destructively
    op.execute(
        """
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS imagery_id TEXT;
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS bbox_xyxy JSONB;
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS crop_path TEXT;
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS sam_iou DOUBLE PRECISION;
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS review_status TEXT NOT NULL DEFAULT 'pending';
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS edited_by TEXT;
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS job_id TEXT;
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS cache_key TEXT;
        ALTER TABLE vlm_extracted_features ADD COLUMN IF NOT EXISTS project_id TEXT;
        """
    )

    # 5. Evolve extraction_cache_log non destructively for exact cache identity & zero-detection caching
    op.execute(
        """
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS imagery_id TEXT NOT NULL DEFAULT '';
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS model_signature TEXT NOT NULL DEFAULT 'IDEA-Research/grounding-dino-base|facebook/sam-vit-base|ViT-L-14';
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS box_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.12;
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS text_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.12;
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS min_score DOUBLE PRECISION NOT NULL DEFAULT 0.22;
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS cache_hash TEXT NOT NULL DEFAULT '';
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS engine_used TEXT NOT NULL DEFAULT 'python_morph';
        ALTER TABLE extraction_cache_log ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
        """
    )

    # Drop legacy 4-column unique constraint if present, replace with cache_hash-aware uniqueness
    constraints = bind.execute(
        sa.text(
            """
            SELECT conname
            FROM pg_constraint
            WHERE conrelid = 'extraction_cache_log'::regclass
              AND contype = 'u';
            """
        )
    ).fetchall()
    for (conname,) in constraints:
        if conname != "uq_cache_log_identity":
            op.execute(f'ALTER TABLE extraction_cache_log DROP CONSTRAINT IF EXISTS "{conname}";')

    # 6. GIS layers & materialized analytical vector results
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS gis_layers (
            id              TEXT PRIMARY KEY,
            project_id      TEXT,
            aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
            name            TEXT NOT NULL,
            layer_type      TEXT NOT NULL,
            source_table    TEXT NOT NULL DEFAULT 'spatial_analysis_features',
            filter_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
            style_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
            z_index         INTEGER NOT NULL DEFAULT 10,
            visible         BOOLEAN NOT NULL DEFAULT TRUE,
            opacity         DOUBLE PRECISION NOT NULL DEFAULT 0.8,
            group_name      TEXT NOT NULL DEFAULT 'Analysis',
            metadata_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_by      TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_gis_layers_aoi ON gis_layers (aoi_id);

        CREATE TABLE IF NOT EXISTS spatial_analysis_features (
            id              SERIAL PRIMARY KEY,
            layer_id        TEXT NOT NULL REFERENCES gis_layers(id) ON DELETE CASCADE,
            aoi_id          TEXT NOT NULL REFERENCES aois(aoi_id) ON DELETE CASCADE,
            operation_type  TEXT NOT NULL,
            properties_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            area_sqm        DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            perimeter_m     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            geom_utm        GEOMETRY(Geometry, 0) NOT NULL,
            geom_4326       GEOMETRY(Geometry, 4326) NOT NULL,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_spatial_analysis_layer ON spatial_analysis_features (layer_id);
        CREATE INDEX IF NOT EXISTS idx_spatial_analysis_aoi ON spatial_analysis_features (aoi_id);
        CREATE INDEX IF NOT EXISTS idx_spatial_analysis_geom_utm ON spatial_analysis_features USING GIST (geom_utm);
        CREATE INDEX IF NOT EXISTS idx_spatial_analysis_geom_4326 ON spatial_analysis_features USING GIST (geom_4326);
        """
    )

    # 7. Jobs, Conversations, Messages, Bookmarks, Saved Queries, Annotations, Audit Logs
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id              TEXT PRIMARY KEY,
            project_id      TEXT,
            aoi_id          TEXT,
            user_id         TEXT,
            job_type        TEXT NOT NULL,
            queue_name      TEXT NOT NULL DEFAULT 'cpu',
            celery_task_id  TEXT,
            status          TEXT NOT NULL DEFAULT 'queued',
            stage           TEXT NOT NULL DEFAULT 'pending',
            progress_pct    DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            params_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
            result_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
            error_message   TEXT,
            started_at      TIMESTAMPTZ,
            completed_at    TIMESTAMPTZ,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status);
        CREATE INDEX IF NOT EXISTS idx_jobs_aoi ON jobs (aoi_id);

        CREATE TABLE IF NOT EXISTS conversations (
            id              TEXT PRIMARY KEY,
            project_id      TEXT,
            aoi_id          TEXT,
            user_id         TEXT,
            title           TEXT NOT NULL DEFAULT 'New Spatial Session',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS messages (
            id              TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role            TEXT NOT NULL,
            content         TEXT NOT NULL,
            tool_calls_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            result_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages (conversation_id, created_at);

        CREATE TABLE IF NOT EXISTS bookmarks (
            id              TEXT PRIMARY KEY,
            project_id      TEXT,
            aoi_id          TEXT,
            user_id         TEXT,
            name            TEXT NOT NULL,
            lon             DOUBLE PRECISION NOT NULL,
            lat             DOUBLE PRECISION NOT NULL,
            height_m        DOUBLE PRECISION NOT NULL DEFAULT 3000.0,
            heading_deg     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            pitch_deg       DOUBLE PRECISION NOT NULL DEFAULT -45.0,
            roll_deg        DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS saved_queries (
            id              TEXT PRIMARY KEY,
            project_id      TEXT,
            aoi_id          TEXT,
            user_id         TEXT,
            title           TEXT NOT NULL,
            prompt          TEXT NOT NULL,
            generated_sql   TEXT DEFAULT '',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS annotations (
            id              TEXT PRIMARY KEY,
            project_id      TEXT,
            aoi_id          TEXT REFERENCES aois(aoi_id) ON DELETE CASCADE,
            user_id         TEXT,
            title           TEXT NOT NULL,
            notes           TEXT DEFAULT '',
            geom_4326       GEOMETRY(Geometry, 4326) NOT NULL,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id              SERIAL PRIMARY KEY,
            user_id         TEXT,
            project_id      TEXT,
            aoi_id          TEXT,
            action          TEXT NOT NULL,
            status          TEXT NOT NULL DEFAULT 'ok',
            detail          TEXT DEFAULT '',
            ip_address      TEXT DEFAULT '',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # 8. Backfill default demo workspace project + imagery_assets + cache hashes safely
    op.execute(
        """
        INSERT INTO projects (id, name, description, is_public_demo, default_aoi_id)
        VALUES (
            'proj_terrasql_demo',
            'TerraSQL Public GeoAI Workspace',
            'Default public workspace hosting Houston Ship Channel and Bengaluru Peenya research AOIs.',
            TRUE,
            'houston_tanks'
        )
        ON CONFLICT (id) DO NOTHING;

        UPDATE aois SET project_id = 'proj_terrasql_demo' WHERE project_id IS NULL;
        UPDATE vlm_extracted_features SET project_id = 'proj_terrasql_demo' WHERE project_id IS NULL;
        """
    )

    # Backfill cache_hash for pre-existing cache entries cleanly in Python
    existing_caches = bind.execute(
        sa.text(
            """
            SELECT cache_id, aoi_id, class_label, extraction_mode, cleaning_mode,
                   imagery_id, model_signature, box_threshold, text_threshold, min_score, cache_hash
            FROM extraction_cache_log
            """
        )
    ).fetchall()

    for row in existing_caches:
        if not row.cache_hash:
            h = compute_extraction_cache_hash(
                aoi_id=row.aoi_id,
                class_label=row.class_label,
                extraction_mode=row.extraction_mode,
                cleaning_mode=row.cleaning_mode,
                imagery_id=row.imagery_id or "",
                model_signature=row.model_signature or DEFAULT_MODEL_SIGNATURE,
                box_threshold=row.box_threshold if row.box_threshold is not None else 0.12,
                text_threshold=row.text_threshold if row.text_threshold is not None else 0.12,
                min_score=row.min_score if row.min_score is not None else 0.22,
            )
            bind.execute(
                sa.text(
                    "UPDATE extraction_cache_log SET cache_hash = :h, engine_used = :eng WHERE cache_id = :cid"
                ),
                {"h": h, "eng": row.cleaning_mode, "cid": row.cache_id},
            )

    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_cache_log_identity
        ON extraction_cache_log (aoi_id, class_label, extraction_mode, cleaning_mode, cache_hash);
        CREATE INDEX IF NOT EXISTS idx_cache_lookup
        ON extraction_cache_log (aoi_id, class_label, cleaning_mode, cache_hash);
        """
    )

    # Backfill imagery_assets rows for existing AOIs that have a non-empty raster_path
    existing_aois = bind.execute(
        sa.text(
            """
            SELECT aoi_id, source_type, raster_path, gsd_meters, utm_epsg,
                   ST_AsText(bbox_4326) AS bbox_wkt
            FROM aois
            WHERE raster_path <> ''
            """
        )
    ).fetchall()

    for aoi in existing_aois:
        img_id = f"img_{aoi.aoi_id}_primary"
        bind.execute(
            sa.text(
                """
                INSERT INTO imagery_assets (
                    id, aoi_id, project_id, provider, gsd_meters, crs_epsg, file_path,
                    bbox_4326, band_names, is_active, metadata_json
                )
                VALUES (
                    :id, :aoi_id, 'proj_terrasql_demo', :provider, :gsd, :epsg, :fpath,
                    ST_SetSRID(ST_GeomFromText(:wkt, 4326), 4326), '["R","G","B"]'::jsonb, TRUE,
                    CAST(:meta AS jsonb)
                )
                ON CONFLICT (id) DO NOTHING;
                """
            ),
            {
                "id": img_id,
                "aoi_id": aoi.aoi_id,
                "provider": aoi.source_type,
                "gsd": aoi.gsd_meters,
                "epsg": aoi.utm_epsg,
                "fpath": aoi.raster_path,
                "wkt": aoi.bbox_wkt,
                "meta": json.dumps({"backfilled": True}),
            },
        )
        bind.execute(
            sa.text("UPDATE aois SET imagery_id = :img_id WHERE aoi_id = :aoi_id AND imagery_id IS NULL"),
            {"img_id": img_id, "aoi_id": aoi.aoi_id},
        )

    # 9. Explicitly scope read-only database permissions (analytical tables ONLY; NEVER users or audit_logs)
    op.execute(
        """
        GRANT USAGE ON SCHEMA public TO terrasql_reader;
        GRANT SELECT ON aois, osm_waterways, osm_roads, osm_buildings,
                        vlm_extracted_features, extraction_cache_log,
                        imagery_assets, gis_layers, spatial_analysis_features
        TO terrasql_reader;
        """
    )


def downgrade() -> None:
    # Conservative downgrade: removes only new TerraSQL 2.0 tables added in 0001 while leaving core tables & data safe
    op.execute(
        """
        DROP TABLE IF EXISTS audit_logs CASCADE;
        DROP TABLE IF EXISTS annotations CASCADE;
        DROP TABLE IF EXISTS saved_queries CASCADE;
        DROP TABLE IF EXISTS bookmarks CASCADE;
        DROP TABLE IF EXISTS messages CASCADE;
        DROP TABLE IF EXISTS conversations CASCADE;
        DROP TABLE IF EXISTS jobs CASCADE;
        DROP TABLE IF EXISTS spatial_analysis_features CASCADE;
        DROP TABLE IF EXISTS gis_layers CASCADE;
        DROP TABLE IF EXISTS imagery_assets CASCADE;
        DROP TABLE IF EXISTS project_members CASCADE;
        DROP TABLE IF EXISTS projects CASCADE;
        DROP TABLE IF EXISTS users CASCADE;
        """
    )
