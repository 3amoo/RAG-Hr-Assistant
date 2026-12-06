# ======================================================
# Import Libs
# ======================================================

from pydantic import BaseModel, Field, field_validator
from typing import Optional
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

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value

class AnswerRequest(SearchRequest):
    conversation_id: UUID | None = None