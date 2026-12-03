"""project index generations and runs

Revision ID: 0004_project_index_generations_and_runs
Revises: 0003_departments
Create Date: 2026-11-25

"""
from typing import Sequence, Union
import re
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "0004_project_index_generations_and_runs"
down_revision: Union[str, None] = "0003_departments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_VECTOR_TABLE_RE = re.compile(r"^vectors_\d+_\d+$")


def upgrade() -> None:
    # ======================================================
    # Part 1: normal tables
    # ======================================================
    op.create_table(
        "project_index_generations",
        sa.Column("generation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("generation_id"),
    )
    op.create_index("ix_project_index_generations_project_id", "project_index_generations", ["project_id"])
    op.create_index("ix_project_index_generations_status", "project_index_generations", ["status"])

    op.add_column("projects", sa.Column("active_generation_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_projects_active_generation_id",
        "projects",
        "project_index_generations",
        ["active_generation_id"],
        ["generation_id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_projects_active_generation_id", "projects", ["active_generation_id"])

    op.create_table(
        "project_index_runs",
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("generation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("celery_task_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("do_reset", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("task_args", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["generation_id"], ["project_index_generations.generation_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_index("ix_project_index_runs_project_id", "project_index_runs", ["project_id"])
    op.create_index("ix_project_index_runs_status", "project_index_runs", ["status"])
    op.create_index("ix_project_index_runs_created_at", "project_index_runs", ["created_at"])
    op.create_index("ix_project_index_runs_celery_task_id", "project_index_runs", ["celery_task_id"])
    op.create_index(
        "uq_project_index_runs_active_project",
        "project_index_runs",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING', 'PROCESSING')"),
    )

    # ======================================================
    # Part 2: dynamic vector tables
    # ======================================================
    bind = op.get_bind()

    rows = bind.execute(text(
        "SELECT tablename FROM pg_tables WHERE tablename LIKE 'vectors_%'"
    )).fetchall()

    for (table_name,) in rows:
        if not _VECTOR_TABLE_RE.match(table_name):
            continue

        parts = table_name.split("_")
        project_id = int(parts[-1])

        op.add_column(table_name, sa.Column("generation_id", postgresql.UUID(as_uuid=True), nullable=True))

        # Dedupe before unique index: keep newest row per chunk_id.
        bind.execute(text(f"""
            DELETE FROM {table_name} a
            USING {table_name} b
            WHERE a.chunk_id = b.chunk_id
              AND a.id < b.id
        """))

        gen_id = uuid.uuid4()
        bind.execute(text("""
            INSERT INTO project_index_generations
                (generation_id, project_id, status, created_at, completed_at, activated_at)
            VALUES
                (:gen_id, :project_id, 'ACTIVE', now(), now(), now())
        """), {"gen_id": str(gen_id), "project_id": project_id})

        bind.execute(text(f"""
            UPDATE {table_name}
            SET generation_id = :gen_id
            WHERE generation_id IS NULL
        """), {"gen_id": str(gen_id)})

        bind.execute(text("""
            UPDATE projects
            SET active_generation_id = :gen_id
            WHERE project_id = :project_id
              AND active_generation_id IS NULL
        """), {"gen_id": str(gen_id), "project_id": project_id})

        op.alter_column(table_name, "generation_id", nullable=False)
        op.create_index(
            f"uq_{table_name}_generation_chunk",
            table_name,
            ["generation_id", "chunk_id"],
            unique=True,
        )
        op.create_index(
            f"ix_{table_name}_generation_id",
            table_name,
            ["generation_id"],
        )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading past 0004_project_index_generations_and_runs is not supported: "
        "runtime pgvector tables reference chunks via foreign keys. "
        "Restore the database from a backup instead."
    )