# =====================================================
# =====================Import Libs=====================
# =====================================================

from typing import Any
from pydantic import BaseModel, Field

# =====================================================
# Func.
# =====================================================
# - Citation — citation envelope returned with an answer
# - RagAnswer — answer payload with citations and confidence flag
# =====================================================

class Citation(BaseModel):
    chunk_id: int
    asset_name: str | None = None
    doc_type: str | None = None
    page: int | None = None
    section: str | None = None
    effective_date: str | None = None
    language: str | None = None
    score: float
    quote: str
    also_in: list[dict[str, Any]] | None = None


class RagAnswer(BaseModel):
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    low_confidence: bool | None = None
    confidence_reason: str | None = None
    upstream_error: str | None = None
    answer_status: str | None = None
