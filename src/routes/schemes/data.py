# ======================================================
# Import Libs
# ======================================================

from pydantic import BaseModel, model_validator


# ======================================================
# Func.
# ======================================================
# - ProcessRequest — request schema for processing jobs
# ======================================================

class ProcessRequest(BaseModel):
    file_id: str | None = None
    chunk_size: int | None = 1000
    overlap_size: int | None = 200
    do_reset: int | None = 0

    @model_validator(mode="after")
    def validate_reset_scope(self):
        if int(self.do_reset or 0) == 1 and self.file_id:
            raise ValueError(
                "A project reset cannot be combined with a specific file_id."
            )
        return self