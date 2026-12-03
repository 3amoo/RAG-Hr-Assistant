# ======================================================
# Import Libs
# ======================================================

from pydantic import BaseModel, Field, field_validator
from typing import Optional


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

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text must not be blank")
        return v