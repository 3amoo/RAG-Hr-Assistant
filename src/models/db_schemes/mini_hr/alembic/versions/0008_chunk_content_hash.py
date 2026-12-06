"""Add a per-asset hash for chunk de-duplication.

Revision ID: 0008_chunk_content_hash
Revises: 0007_department_fk
"""
import hashlib
import re
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_chunk_content_hash"
down_revision: Union[str, None] = "0007_department_fk"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BATCH_SIZE = 1000
_WHITESPACE = re.compile(r"\s+")


def _hash(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = _WHITESPACE.sub(" ", normalized).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def upgrade() -> None:
    op.add_column(
        "chunks",
        sa.Column("chunk_hash", sa.String(length=64), nullable=True),
    )

    bind = op.get_bind()
    last_id = 0

    while True:
        rows = bind.execute(
            sa.text(
                "SELECT chunk_id, chunk_asset_id, chunk_text "
                "FROM chunks WHERE chunk_id > :last_id "
                "ORDER BY chunk_id LIMIT :batch_size"
            ),
            {"last_id": last_id, "batch_size": _BATCH_SIZE},
        ).fetchall()

        if not rows:
            break

        asset_ids = sorted({row.chunk_asset_id for row in rows})
        existing_rows = bind.execute(
            sa.text(
                "SELECT chunk_asset_id, chunk_hash FROM chunks "
                "WHERE chunk_asset_id = ANY(:asset_ids) "
                "AND chunk_hash IS NOT NULL"
            ),
            {"asset_ids": asset_ids},
        ).fetchall()
        seen = {(row.chunk_asset_id, row.chunk_hash) for row in existing_rows}

        updates = []
        for row in rows:
            digest = _hash(row.chunk_text)
            key = (row.chunk_asset_id, digest)
            if key not in seen:
                seen.add(key)
                updates.append({"chunk_id": row.chunk_id, "digest": digest})

        if updates:
            bind.execute(
                sa.text(
                    "UPDATE chunks SET chunk_hash = :digest "
                    "WHERE chunk_id = :chunk_id"
                ),
                updates,
            )

        last_id = rows[-1].chunk_id

    op.create_index(
        "ux_chunk_asset_hash",
        "chunks",
        ["chunk_asset_id", "chunk_hash"],
        unique=True,
        postgresql_where=sa.text("chunk_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ux_chunk_asset_hash", table_name="chunks")
    op.drop_column("chunks", "chunk_hash")