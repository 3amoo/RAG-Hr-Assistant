# ======================================================
# Import Libs
# ======================================================

import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, func, and_
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from .mini_hr_base import SQLAlchemyBase


# ======================================================
# Func.
# ======================================================
# - DataChunk — SQLAlchemy model for indexed text chunks
# - RetrievedDocument — search result with metadata and score
# ======================================================

class DataChunk(SQLAlchemyBase):

    __tablename__ = "chunks"

    chunk_id = Column(Integer, primary_key=True, autoincrement=True)
    chunk_uuid = Column(
        UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False
    )

    chunk_text = Column(Text, nullable=False)
    chunk_metadata = Column(JSONB, nullable=True)
    chunk_order = Column(Integer, nullable=False)
    chunk_hash = Column(String(length=64), nullable=True)

    chunk_project_id = Column(Integer, ForeignKey("projects.project_id"), nullable=False)
    chunk_asset_id = Column(Integer, ForeignKey("assets.asset_id"), nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)
    chunk_retired_at = Column(DateTime(timezone=True), nullable=True)
    chunk_batch_id = Column(UUID(as_uuid=True), nullable=True)


    project = relationship("Project", back_populates="chunks")
    asset = relationship("Asset", back_populates="chunks")

    __table_args__ = (
        Index("ix_chunk_project_id", chunk_project_id),
        Index("ix_chunk_asset_id", chunk_asset_id),
        Index("ix_chunk_project_order_id", chunk_project_id, chunk_order, chunk_id),
        Index(
            "ux_chunk_asset_hash",
            chunk_asset_id,
            chunk_hash,
            unique=True,
            postgresql_where=and_(
                chunk_hash.is_not(None),
                chunk_batch_id.is_(None),
                chunk_retired_at.is_(None),
            ),
        ),
    )


class RetrievedDocument(BaseModel):
    text: str
    score: float
    chunk_id: int | None = None
    metadata: dict[str, Any] = {}
