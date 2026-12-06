"""Add explicit General visibility to assets.

Revision ID: 0009_asset_general_scope
Revises: 0008_chunk_content_hash
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_asset_general_scope"
down_revision: Union[str, None] = "0008_chunk_content_hash"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "assets",
        sa.Column(
            "is_general",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_check_constraint(
        "ck_assets_general_has_no_department",
        "assets",
        "NOT is_general OR department_id IS NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_assets_general_has_no_department",
        "assets",
        type_="check",
    )
    op.drop_column("assets", "is_general")