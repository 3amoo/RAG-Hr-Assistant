"""Add project-scoped original filename keys.

Revision ID: 0012_asset_name_key
Revises: 0011_conversation_history
"""
import os
import re
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012_asset_name_key"
down_revision: Union[str, None] = "0011_conversation_history"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RANDOM_PREFIX = re.compile(r"^[a-z0-9]{12}_(?P<original_name>.+)$")
_INVALID_FILENAME_CHARS = re.compile(r"[^\w. ]")
_WHITESPACE = re.compile(r"\s+")
_BATCH_SIZE = 500


def _key_from_stored_name(stored_name: str) -> str:
    stored_name = stored_name or "upload"
    match = _RANDOM_PREFIX.fullmatch(stored_name)
    original_name = match.group("original_name") if match else stored_name

    cleaned = _INVALID_FILENAME_CHARS.sub("", original_name.strip())
    cleaned = cleaned.replace(" ", "_") or "upload"
    name_without_extension = os.path.splitext(cleaned)[0]
    normalized = unicodedata.normalize("NFKC", name_without_extension).casefold()
    normalized = _WHITESPACE.sub("_", normalized).strip(" _")
    return normalized or "upload"


def upgrade() -> None:
    op.add_column(
        "assets",
        sa.Column("asset_name_key", sa.String(), nullable=True),
    )

    bind = op.get_bind()
    project_ids = bind.execute(
        sa.text("SELECT DISTINCT asset_project_id FROM assets ORDER BY asset_project_id")
    ).scalars().all()

    # Keep the oldest asset (lowest asset_id) for each project/name key.
    # Existing duplicate assets and their chunks are not deleted. Their key
    # remains NULL, so the partial unique index can be created without loss.
    for project_id in project_ids:
        seen_keys = set()
        last_asset_id = 0

        while True:
            rows = bind.execute(
                sa.text(
                    "SELECT asset_id, asset_name FROM assets "
                    "WHERE asset_project_id = :project_id "
                    "AND asset_id > :last_asset_id "
                    "ORDER BY asset_id LIMIT :batch_size"
                ),
                {
                    "project_id": project_id,
                    "last_asset_id": last_asset_id,
                    "batch_size": _BATCH_SIZE,
                },
            ).fetchall()
            if not rows:
                break

            updates = []
            for row in rows:
                key = _key_from_stored_name(row.asset_name)
                if key not in seen_keys:
                    seen_keys.add(key)
                    updates.append({"asset_id": row.asset_id, "name_key": key})
                # Later legacy duplicates deliberately remain NULL.

            if updates:
                bind.execute(
                    sa.text(
                        "UPDATE assets SET asset_name_key = :name_key "
                        "WHERE asset_id = :asset_id"
                    ),
                    updates,
                )

            last_asset_id = rows[-1].asset_id

    op.create_index(
        "uq_assets_project_name_key",
        "assets",
        ["asset_project_id", "asset_name_key"],
        unique=True,
        postgresql_where=sa.text("asset_name_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_assets_project_name_key", table_name="assets")
    op.drop_column("assets", "asset_name_key")