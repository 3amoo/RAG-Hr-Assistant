# ======================================================
# Import Libs
# ======================================================

import os
from dataclasses import dataclass, field
from models import ProcessingEnum

from .BaseController import BaseController
from .ProjectController import ProjectController


# ======================================================
# Func.
# ======================================================
# - Document — in-memory representation of a processed document
# - ProcessController — convert uploaded files into clean text chunks
#   - __init__ — initialize instance state and dependencies
#   - get_file_extension — normalize the file extension
#   - get_file_content — read text from PDF or TXT files
#   - process_file_content — split raw text into overlapping chunks
#   - process_simpler_splitter — fallback character-based text splitter
# ======================================================

try:  # PyMuPDF >= 1.24 exposes the `pymupdf` module name
    import pymupdf
except ImportError:  # pragma: no cover - fallback for older PyMuPDF
    import fitz as pymupdf


@dataclass
class Document:
    page_content: str
    metadata: dict = field(default_factory=dict)


class ProcessController(BaseController):

    def __init__(self, project_id: str):
        super().__init__()

        self.project_id = project_id
        self.project_path = ProjectController().get_project_path(project_id=project_id)

    def get_file_extension(self, file_id: str):
        return os.path.splitext(file_id)[-1].lower()

    def get_file_content(self, file_id: str):
        if (
            not file_id
            or os.path.basename(file_id) != file_id
            or "\\" in file_id
            or file_id in (".", "..")
        ):
            return None

        project_root = os.path.realpath(self.project_path)
        file_path = os.path.realpath(os.path.join(project_root, file_id))
        if os.path.commonpath([project_root, file_path]) != project_root:
            return None

        file_ext = self.get_file_extension(file_id=file_id)

        if not os.path.exists(file_path):
            return None

        if file_ext == ProcessingEnum.TXT.value:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                return [Document(page_content=f.read(), metadata={"source": file_id})]

        if file_ext == ProcessingEnum.PDF.value:
            documents = []
            with pymupdf.open(file_path) as pdf:
                for page in pdf:
                    documents.append(
                        Document(
                            page_content=page.get_text("text"),
                            metadata={
                                "source": file_id,
                                "page": page.number + 1,
                            },
                        )
                    )
            return documents

        return None
    def _split_text_spans(
        self,
        text: str,
        chunk_size: int,
        overlap_size: int,
    ):
        text = text or ""

        chunk_size = max(int(chunk_size or 1000), 1)
        overlap_size = max(int(overlap_size or 0), 0)
        overlap_size = min(overlap_size, chunk_size - 1)

        spans = []
        start = 0

        while start < len(text):
            end = min(start + chunk_size, len(text))

            if end < len(text):
                newline = text.rfind("\n", start, end)
                space = text.rfind(" ", start, end)
                boundary = max(newline, space)

                if boundary > start + chunk_size // 2:
                    end = boundary

            chunk_text = text[start:end]

            if chunk_text.strip():
                spans.append((start, end, chunk_text.strip()))

            if end >= len(text):
                break

            start = max(end - overlap_size, start + 1)

        return spans

    def process_file_content(
        self,
        file_content: list,
        file_id: str,
        chunk_size: int = 1000,
        overlap_size: int = 200,
    ):
        if not file_content:
            return []

        pieces = []
        page_spans = []
        cursor = 0

        # Join all pages and record their positions.
        for record in file_content:
            page_text = (record.page_content or "").strip()

            if not page_text:
                continue

            if pieces:
                pieces.append("\n\n")
                cursor += 2

            start = cursor
            pieces.append(page_text)
            cursor += len(page_text)
            end = cursor

            page = (record.metadata or {}).get("page")

            if page is not None:
                page_spans.append((start, end, int(page)))

        full_text = "".join(pieces)

        if not full_text.strip():
            return []

        chunks = []

        # Split the complete document, not individual pages.
        for start, end, chunk_text in self._split_text_spans(
            full_text,
            chunk_size=chunk_size,
            overlap_size=overlap_size,
        ):
            metadata = {
                "source": file_id,
            }

            # Find every page overlapping this chunk.
            overlapping_pages = [
                page
                for page_start, page_end, page in page_spans
                if page_start < end and page_end > start
            ]

            if overlapping_pages:
                metadata["page"] = overlapping_pages[0]

                # Only add page_end when the chunk crosses pages.
                if overlapping_pages[-1] != overlapping_pages[0]:
                    metadata["page_end"] = overlapping_pages[-1]

            chunks.append(
                Document(
                    page_content=chunk_text,
                    metadata=metadata,
                )
            )

        return chunks



    def process_simpler_splitter(self, text: str, metadata: dict,
                                 chunk_size: int, overlap_size: int = 200):
        text = (text or "").strip()
        if not text:
            return []

        chunk_size = max(int(chunk_size or 1000), 1)
        overlap_size = max(int(overlap_size or 0), 0)
        overlap_size = min(overlap_size, chunk_size - 1)

        chunks = []
        start = 0
        text_length = len(text)

        while start < text_length:
            end = min(start + chunk_size, text_length)

            # Prefer a natural boundary when one is close to the limit.
            if end < text_length:
                newline = text.rfind("\n", start, end)
                if newline > start + chunk_size // 2:
                    end = newline
                else:
                    space = text.rfind(" ", start, end)
                    if space > start + chunk_size // 2:
                        end = space

            chunk_text = text[start:end].strip()
            if chunk_text:
                chunks.append(
                    Document(page_content=chunk_text, metadata=dict(metadata))
                )

            if end >= text_length:
                break

            start = max(end - overlap_size, start + 1)

        return chunks
