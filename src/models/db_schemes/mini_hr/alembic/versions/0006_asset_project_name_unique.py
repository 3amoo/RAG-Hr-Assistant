"""add unique index on assets (project, name)

Revision ID: 0006_asset_project_name_unique
Revises: 0005_chunk_project_order_index
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "0006_asset_project_name_unique"
down_revision: Union[str, None] = "0005_chunk_project_order_index"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # Duplicate asset rows can already exist because get_asset_record() only
    # reads (project, name). Reattach their chunks to the oldest row first,
    # otherwise the FK chunks.chunk_asset_id blocks the DELETE.
    bind.execute(text("""
        WITH duplicate_groups AS (
            SELECT asset_project_id, asset_name, MIN(asset_id) AS keep_id
            FROM assets
            GROUP BY asset_project_id, asset_name
            HAVING COUNT(*) > 1
        ), reattach AS (
            UPDATE chunks c
            SET chunk_asset_id = d.keep_id
            FROM duplicate_groups d
            WHERE c.chunk_asset_id IN (
                SELECT a.asset_id
                FROM assets a
                WHERE a.asset_project_id = d.asset_project_id
                  AND a.asset_name = d.asset_name
                  AND a.asset_id > d.keep_id
            )
            RETURNING c.chunk_id
        )
        DELETE FROM assets a
        USING duplicate_groups d
        WHERE a.asset_project_id = d.asset_project_id
          AND a.asset_name = d.asset_name
          AND a.asset_id > d.keep_id
    """))

    op.create_index(
        "uq_assets_project_name",
        "assets",
        ["asset_project_id", "asset_name"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_assets_project_name", table_name="assets")