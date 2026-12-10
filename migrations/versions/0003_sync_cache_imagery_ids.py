"""Sync backfilled imagery_id and cache_hash on existing extraction_cache_log entries."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from src.vision.cache_utils import DEFAULT_MODEL_SIGNATURE, compute_extraction_cache_hash

revision = "0003_sync_cache_imagery_ids"
down_revision = "0002_lockdown_reader_privileges"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """
            SELECT c.cache_id, c.aoi_id, c.class_label, c.extraction_mode, c.cleaning_mode,
                   c.box_threshold, c.text_threshold, c.min_score, c.model_signature,
                   COALESCE(a.imagery_id, '') AS active_imagery_id
            FROM extraction_cache_log c
            JOIN aois a ON c.aoi_id = a.aoi_id
            WHERE (c.imagery_id = '' OR c.imagery_id IS NULL)
              AND a.imagery_id IS NOT NULL
              AND a.imagery_id <> '';
            """
        )
    ).fetchall()

    for r in rows:
        new_hash = compute_extraction_cache_hash(
            aoi_id=r.aoi_id,
            class_label=r.class_label,
            extraction_mode=r.extraction_mode,
            cleaning_mode=r.cleaning_mode,
            imagery_id=r.active_imagery_id,
            model_signature=r.model_signature or DEFAULT_MODEL_SIGNATURE,
            box_threshold=r.box_threshold if r.box_threshold is not None else 0.12,
            text_threshold=r.text_threshold if r.text_threshold is not None else 0.12,
            min_score=r.min_score if r.min_score is not None else 0.22,
        )
        bind.execute(
            sa.text(
                """
                UPDATE extraction_cache_log
                SET imagery_id = :img, cache_hash = :ch
                WHERE cache_id = :cid;
                """
            ),
            {"img": r.active_imagery_id, "ch": new_hash, "cid": r.cache_id},
        )


def downgrade() -> None:
    pass
