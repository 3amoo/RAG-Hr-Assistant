# ======================================================
# Import Libs
# ======================================================

from pydantic import BaseModel

# ======================================================
# Func.
# ======================================================
# - Citation — citation envelope returned with an answer
# - RagAnswer — answer payload with citations and confidence flag
# ======================================================

class Citation(BaseModel):
    chunk_id: int | None = None
    asset_name: str | None = None
    doc_type: str | None = None
    page: int | None = None
    section: str | None = None
    score: float
    quote: str


class RagAnswer(BaseModel):
    answer: str
    citations: list[Citation] = []
    low_confidence: bool = False
    upstream_error: str | None = None