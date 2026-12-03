# ======================================================
# Import Libs
# ======================================================

import uuid

from sqlalchemy import Column, DateTime, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .mini_hr_base import SQLAlchemyBase


# ======================================================
# Func.
# ======================================================
# - Department — SQLAlchemy model for departments
# ======================================================

class Department(SQLAlchemyBase):

    __tablename__ = "departments"

    department_id = Column(Integer, primary_key=True, autoincrement=True)
    department_uuid = Column(
        UUID(as_uuid=True), default=uuid.uuid4, nullable=False
    )
    name = Column(String(length=255), nullable=False)
    description = Column(String(length=1000), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    assets = relationship("Asset", back_populates="department")

    __table_args__ = (
        Index("ix_departments_department_uuid", "department_uuid", unique=True),
        Index("ix_departments_name", "name", unique=True),
    )