"""asset department foreign key with department soft delete

Revision ID: 0007_department_fk
Revises: 0006_asset_project_name_unique
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_department_fk"
down_revision: Union[str, None] = "0006_asset_project_name_unique"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "departments",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column("assets", sa.Column("department_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_assets_department_id",
        "assets",
        "departments",
        ["department_id"],
        ["department_id"],
    )
    op.create_index(
        "ix_asset_department_id",
        "assets",
        ["department_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_asset_department_id", table_name="assets")
    op.drop_constraint("fk_assets_department_id", "assets", type_="foreignkey")
    op.drop_column("assets", "department_id")
    op.drop_column("departments", "deleted_at")