"""Add project-scoped SHA-256 hashes for uploaded file content.

Revision ID: 0013_asset_content_sha256
Revises: 0012_asset_name_key
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013_asset_content_sha256"
down_revision: Union[str, None] = "0012_asset_name_key"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "assets",
        sa.Column("asset_content_sha256", sa.String(length=64), nullable=True),
    )

    op.create_index(
        "uq_assets_project_content_sha256",
        "assets",
        ["asset_project_id", "asset_content_sha256"],
        unique=True,
        postgresql_where=sa.text("asset_content_sha256 IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_assets_project_content_sha256",
        table_name="assets",
    )
    op.drop_column("assets", "asset_content_sha256")