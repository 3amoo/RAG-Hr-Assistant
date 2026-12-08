# ======================================================
# Import Libs
# ======================================================

from .BaseController import BaseController
from .ProjectController import ProjectController
from utils.asset_name import build_asset_name_key
from fastapi import UploadFile
from models import ResponseSignal
import re
import os
import codecs
from pathlib import Path


# ======================================================
# Func.
# ======================================================
# - DataController — validate and stage uploaded documents
#   - __init__ — initialize instance state and dependencies
#   - validate_uploaded_file — check file type and size before storage
#   - validate_file_signature — check PDF/UTF-8 content before storage
#   - generate_unique_filepath — build a collision-free storage path
#   - get_clean_file_name — sanitize an uploaded file name
# ======================================================

class DataController(BaseController):
    
    def __init__(self):
        super().__init__()
        self.size_scale = 1048576 # convert MB to bytes

    def validate_uploaded_file(self, file: UploadFile):

        if file.content_type not in self.app_settings.FILE_ALLOWED_TYPES:
            return False, ResponseSignal.FILE_TYPE_NOT_SUPPORTED.value

        file_size = file.size or 0
        if file_size > self.app_settings.FILE_MAX_SIZE * self.size_scale:
            return False, ResponseSignal.FILE_SIZE_EXCEEDED.value

        return True, ResponseSignal.FILE_VALIDATED_SUCCESS.value


    def validate_file_signature(self, filename: str, header: bytes) -> bool:
        """Cheap content check on the first bytes. Raises ValueError on mismatch."""
        suffix = Path(filename or "").suffix.lower()

        if not header:
            raise ValueError("The uploaded file is empty.")

        if suffix == ".pdf":
            if not header.startswith(b"%PDF-"):
                raise ValueError("The uploaded file is not a valid PDF file.")
            return True

        if suffix == ".txt":
            # The sample may cut a multi-byte character; the full file is
            # validated while it is saved (see upload route).
            decoder = codecs.getincrementaldecoder("utf-8-sig")()
            try:
                decoder.decode(header, final=False)
            except UnicodeDecodeError as exc:
                raise ValueError("The uploaded text file must be UTF-8 encoded.") from exc
            return True

        raise ValueError("Only PDF and UTF-8 text files are supported.")


    def generate_unique_filepath(self, orig_file_name: str, project_id: str):

        random_key = self.generate_random_string()
        project_path = ProjectController().get_project_path(project_id=project_id)

        cleaned_file_name = self.get_clean_file_name(
            orig_file_name=orig_file_name
        )

        new_file_path = os.path.join(
            project_path,
            random_key + "_" + cleaned_file_name
        )

        while os.path.exists(new_file_path):
            random_key = self.generate_random_string()
            new_file_path = os.path.join(
                project_path,
                random_key + "_" + cleaned_file_name
            )

        return new_file_path, random_key + "_" + cleaned_file_name

    def get_clean_file_name(self, orig_file_name: str):

        orig_file_name = orig_file_name or "upload"

        # Keep word chars, dots, and spaces; then convert spaces to underscores.
        cleaned_file_name = re.sub(
            r"[^\w. ]", "", orig_file_name.strip()
        ).replace(" ", "_")

        return cleaned_file_name or "upload"


    def get_asset_name_key(self, orig_file_name: str) -> str:
        """Return the duplicate-check key for an uploaded original filename."""
        cleaned_file_name = self.get_clean_file_name(orig_file_name)
        return build_asset_name_key(cleaned_file_name)
