# ======================================================
# Import Libs
# ======================================================

from pydantic import BaseModel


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