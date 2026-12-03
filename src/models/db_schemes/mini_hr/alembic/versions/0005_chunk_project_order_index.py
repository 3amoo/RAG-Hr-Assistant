"""add composite index for keyset chunk pagination

Revision ID: 0005_chunk_project_order_index
Revises: 0004_project_index_generations_and_runs
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0005_chunk_project_order_index"
down_revision: Union[str, None] = "0004_project_index_generations_and_runs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_chunk_project_order_id",
        "chunks",
        ["chunk_project_id", "chunk_order", "chunk_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_chunk_project_order_id", table_name="chunks")