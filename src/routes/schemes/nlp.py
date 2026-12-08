# ======================================================
# Import Libs
# ======================================================

from datetime import date
from pydantic import BaseModel, Field, field_validator
from typing import Literal, Optional
from uuid import UUID

# ======================================================
# Func.
# ======================================================
# - PushRequest — request schema for queue-and-process jobs
# - SearchRequest — request schema for search and answer calls
# ======================================================

class PushRequest(BaseModel):
    do_reset: Optional[int] = 0

class SearchRequest(BaseModel):
    text: str = Field(min_length=1)
    limit: int = Field(default=10, ge=1, le=50)
    department_id: int = Field(gt=0)
    language: Optional[Literal["ar", "en"]] = None
    doc_type: Optional[str] = Field(default=None, max_length=100)
    as_of: Optional[date] = None

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value

    @field_validator("doc_type")
    @classmethod
    def doc_type_not_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        return value or None

class AnswerRequest(SearchRequest):
    conversation_id: UUID | None = None