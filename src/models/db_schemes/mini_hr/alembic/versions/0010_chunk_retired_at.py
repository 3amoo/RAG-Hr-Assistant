
"""Add staging and retirement fields to chunks.

Revision ID: 0010_chunk_retired_at
Revises: 0009_asset_general_scope
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0010_chunk_retired_at"
down_revision: Union[str, None] = "0009_asset_general_scope"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chunks",
        sa.Column(
            "chunk_retired_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.add_column(
        "chunks",
        sa.Column(
            "chunk_batch_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )

    op.drop_index(
        "ux_chunk_asset_hash",
        table_name="chunks",
    )

    op.create_index(
        "ux_chunk_asset_hash",
        "chunks",
        ["chunk_asset_id", "chunk_hash"],
        unique=True,
        postgresql_where=sa.text(
            "chunk_hash IS NOT NULL "
            "AND chunk_batch_id IS NULL "
            "AND chunk_retired_at IS NULL"
        ),
    )

    op.create_index(
        "ix_chunks_project_batch_id",
        "chunks",
        ["chunk_project_id", "chunk_batch_id", "chunk_id"],
    )


def downgrade() -> None:
    bind = op.get_bind()

    pending = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM chunks "
            "WHERE chunk_batch_id IS NOT NULL "
            "OR chunk_retired_at IS NOT NULL"
        )
    ).scalar_one()

    if pending:
        raise RuntimeError(
            "Cannot downgrade while staged or retired chunks exist. "
            "Complete or clean up reset batches first."
        )

    op.drop_index(
        "ix_chunks_project_batch_id",
        table_name="chunks",
    )

    op.drop_index(
        "ux_chunk_asset_hash",
        table_name="chunks",
    )

    op.create_index(
        "ux_chunk_asset_hash",
        "chunks",
        ["chunk_asset_id", "chunk_hash"],
        unique=True,
        postgresql_where=sa.text("chunk_hash IS NOT NULL"),
    )

    op.drop_column("chunks", "chunk_batch_id")
    op.drop_column("chunks", "chunk_retired_at")
