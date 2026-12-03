# ======================================================
# Import Libs
# ======================================================

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from .mini_hr_base import SQLAlchemyBase


# ======================================================
# Func.
# ======================================================
# - ProjectIndexRun — idempotent indexing run / project lock record
# ======================================================

class ProjectIndexRun(SQLAlchemyBase):

    __tablename__ = "project_index_runs"

    # Created at enqueue time; retries/duplicate deliveries reuse it.
    run_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    project_id = Column(
        Integer, ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=False
    )
    generation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("project_index_generations.generation_id", ondelete="SET NULL"),
        nullable=True,
    )

    celery_task_id = Column(String(36), nullable=True)
    status = Column(String(20), nullable=False, default="PENDING")  # PENDING|PROCESSING|COMPLETED|FAILED
    do_reset = Column(Integer, nullable=False, default=0)

    task_args = Column(JSONB, nullable=True)
    result = Column(JSONB, nullable=True)
    error = Column(String, nullable=True)

    started_at = Column(DateTime(timezone=True), nullable=True)
    heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)

    project = relationship("Project", foreign_keys=[project_id])
    generation = relationship("ProjectIndexGeneration", foreign_keys=[generation_id])

    __table_args__ = (
        Index("ix_project_index_runs_project_id", project_id),
        Index("ix_project_index_runs_status", status),
        Index("ix_project_index_runs_created_at", created_at),
        Index("ix_project_index_runs_celery_task_id", celery_task_id),
        # Project lock: at most one active run per project.
        Index(
            "uq_project_index_runs_active_project",
            project_id,
            unique=True,
            postgresql_where=(status.in_(["PENDING", "PROCESSING"])),
        ),
    )