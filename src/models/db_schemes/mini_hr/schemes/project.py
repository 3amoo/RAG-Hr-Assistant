# ======================================================
# Import Libs
# ======================================================

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Integer, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship


from .mini_hr_base import SQLAlchemyBase


# ======================================================
# Func.
# ======================================================
# - Project — SQLAlchemy model for projects
# ======================================================

class Project(SQLAlchemyBase):

    __tablename__ = "projects"

    project_id = Column(Integer, primary_key=True, autoincrement=True)
    project_uuid = Column(
        UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False
    )
    active_generation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("project_index_generations.generation_id", ondelete="SET NULL"),
        nullable=True,
    )

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)

    chunks = relationship("DataChunk", back_populates="project")
    assets = relationship("Asset", back_populates="project")

    active_generation = relationship(
        "ProjectIndexGeneration",
        foreign_keys=[active_generation_id],
        post_update=True,
    )