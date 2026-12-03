# ======================================================
# Import Libs
# ======================================================

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .mini_hr_base import SQLAlchemyBase


# ======================================================
# Func.
# ======================================================
# - ProjectIndexGeneration — staged vector-index generation for a project
# ======================================================

class ProjectIndexGeneration(SQLAlchemyBase):

    __tablename__ = "project_index_generations"

    generation_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(
        Integer, ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=False
    )

    # PENDING | BUILDING | FAILED | SUPERSEDED | ACTIVE
    status = Column(String(20), nullable=False, default="PENDING")

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)
    activated_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    project = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        Index("ix_project_index_generations_project_id", project_id),
        Index("ix_project_index_generations_status", status),
    )