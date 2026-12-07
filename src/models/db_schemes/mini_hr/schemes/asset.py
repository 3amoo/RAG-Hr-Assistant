# ======================================================
# Import Libs
# ======================================================

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Boolean,func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from .mini_hr_base import SQLAlchemyBase


# ======================================================
# Func.
# ======================================================
# - Asset — SQLAlchemy model for uploaded files
# ======================================================

class Asset(SQLAlchemyBase):

    __tablename__ = "assets"

    asset_id = Column(Integer, primary_key=True, autoincrement=True)
    asset_uuid = Column(
        UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False
    )

    asset_type = Column(String, nullable=False)
    asset_name = Column(String, nullable=False)
    asset_name_key = Column(String, nullable=True)
    asset_content_sha256 = Column(String(length=64), nullable=True)
    asset_size = Column(Integer, nullable=False)
    asset_config = Column(JSONB, nullable=True)

    asset_project_id = Column(Integer, ForeignKey("projects.project_id"), nullable=False)
    department_id = Column(Integer, ForeignKey("departments.department_id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)

    is_general = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )


    project = relationship("Project", back_populates="assets")
    department = relationship("Department", back_populates="assets")
    chunks = relationship("DataChunk", back_populates="asset")

    __table_args__ = (
        Index("ix_asset_project_id", asset_project_id),
        Index("ix_asset_department_id", department_id),
        Index("ix_asset_type", asset_type),
        Index("uq_assets_project_name", asset_project_id, asset_name, unique=True),
        Index(
            "uq_assets_project_name_key",
            asset_project_id,
            asset_name_key,
            unique=True,
            postgresql_where=asset_name_key.is_not(None),
        ),
        Index(
            "uq_assets_project_content_sha256",
            asset_project_id,
            asset_content_sha256,
            unique=True,
            postgresql_where=asset_content_sha256.is_not(None),
        ),
    )