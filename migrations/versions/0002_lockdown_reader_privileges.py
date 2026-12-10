"""Revoke unintended default privileges from terrasql_reader and enforce least-privilege analytical access."""
from __future__ import annotations

from alembic import op

revision = "0002_lockdown_reader_privileges"
down_revision = "0001_terrasql_2_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        REVOKE ALL PRIVILEGES ON users, projects, project_members, jobs,
            conversations, messages, bookmarks, saved_queries,
            annotations, audit_logs, alembic_version
        FROM terrasql_reader;

        ALTER DEFAULT PRIVILEGES IN SCHEMA public
        REVOKE SELECT ON TABLES FROM terrasql_reader;

        ALTER DEFAULT PRIVILEGES FOR ROLE terrasql_admin IN SCHEMA public
        REVOKE SELECT ON TABLES FROM terrasql_reader;

        GRANT USAGE ON SCHEMA public TO terrasql_reader;
        GRANT SELECT ON aois, osm_waterways, osm_roads, osm_buildings,
                        vlm_extracted_features, extraction_cache_log,
                        imagery_assets, gis_layers, spatial_analysis_features
        TO terrasql_reader;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER DEFAULT PRIVILEGES IN SCHEMA public
        GRANT SELECT ON TABLES TO terrasql_reader;
        """
    )
