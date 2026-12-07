# ======================================================
# Import Libs
# ======================================================

import os
import re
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


    @staticmethod
    def _is_structural_line(line: str) -> bool:
        line = line.strip()
        if not line:
            return False

        patterns = [
            r"^#{1,6}\s+\S",
            r"^(?:chapter|section|article|clause|policy|part)\s+\S",
            r"^(?:المادة|البند|الفصل|القسم|الباب|الفقرة)",
            r"^\(?[0-9٠-٩]+(?:[.٫][0-9٠-٩]+)*(?:[.)-])?\s+\S",
        ]

        if any(re.match(pattern, line, re.IGNORECASE) for pattern in patterns):
            return True

        # Detect short Title Case or UPPERCASE headings.
        words = line.split()
        connectors = {"and", "or", "of", "for", "the", "to", "in", "on", "by"}

        return (
            len(line) <= 80
            and 1 <= len(words) <= 8
            and not line.endswith((".", "!", "?", ";", ":", "،", "؛"))
            and all(
                word[0].isupper() or word.lower() in connectors
                for word in words
            )
        )

    @staticmethod
    def _detect_text_language(text: str) -> str | None:
        """Detect Arabic or English from the dominant alphabet."""
        arabic_count = len(re.findall(r"[\u0600-\u06FF]", text or ""))
        latin_count = len(re.findall(r"[A-Za-z]", text or ""))

        if arabic_count > latin_count:
            return "ar"
        if latin_count > arabic_count:
            return "en"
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

        # Find headings and numbered clauses before splitting.
        structural_starts = []

        for match in re.finditer(r"(?m)^[ \t]*(?=\S)", text):
            line_start = match.start()
            line_end = text.find("\n", line_start)

            if line_end == -1:
                line_end = len(text)

            line = text[line_start:line_end].strip()

            if self._is_structural_line(line):
                structural_starts.append(line_start)

        spans = []
        start = 0

        while start < len(text):
            end = min(start + chunk_size, len(text))
            structural_boundary = False

            # Prefer a heading or clause boundary when it is near the limit.
            candidates = [
                position
                for position in structural_starts
                if start + chunk_size // 2 < position <= end
            ]

            if candidates:
                end = max(candidates)
                structural_boundary = True
            elif end < len(text):
                threshold = start + chunk_size // 2

                paragraph = text.rfind("\n\n", start + 1, end)
                newline = text.rfind("\n", start + 1, end)
                space = text.rfind(" ", start + 1, end)

                if paragraph > threshold:
                    end = paragraph
                elif newline > threshold:
                    end = newline
                elif space > threshold:
                    end = space

            chunk_text = text[start:end]

            if chunk_text.strip():
                spans.append((start, end, chunk_text.strip()))

            if end >= len(text):
                break

            # Do not overlap across a structural section boundary.
            if structural_boundary:
                start = end
            else:
                start = max(end - overlap_size, start + 1)

        return spans

    def process_file_content(
        self,
        file_content: list,
        file_id: str,
        chunk_size: int = 1000,
        overlap_size: int = 200,
        asset_metadata: dict | None = None,
    ):
        chunks = []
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

        asset_metadata = (
            asset_metadata if isinstance(asset_metadata, dict) else {}
        )

        section_headings = []

        # Collect structural headings and their positions in the document.
        for match in re.finditer(r"(?m)^[ \t]*(?=\S)", full_text):
            line_start = match.start()
            line_end = full_text.find("\n", line_start)

            if line_end == -1:
                line_end = len(full_text)

            heading = full_text[line_start:line_end].strip()

            if self._is_structural_line(heading):
                heading = re.sub(r"^#{1,6}\s*", "", heading).strip()
                section_headings.append((line_start, heading))

        heading_cursor = 0
        current_section = None

        for start, end, chunk_text in self._split_text_spans(
            full_text,
            chunk_size=chunk_size,
            overlap_size=overlap_size,
        ):
            while (
                heading_cursor < len(section_headings)
                and section_headings[heading_cursor][0] < end
            ):
                current_section = section_headings[heading_cursor][1]
                heading_cursor += 1

            metadata = {"source": file_id}

            # Copy only explicitly supplied document metadata.
            for key in ("doc_type", "effective_date"):
                value = asset_metadata.get(key)
                if isinstance(value, str) and value.strip():
                    metadata[key] = value.strip()

            supplied_language = asset_metadata.get("language")
            if supplied_language in {"ar", "en"}:
                metadata["language"] = supplied_language
            else:
                detected_language = self._detect_text_language(chunk_text)
                if detected_language:
                    metadata["language"] = detected_language

            if current_section:
                metadata["section"] = current_section

            # Find every page overlapping this chunk.
            overlapping_pages = [
                page
                for page_start, page_end, page in page_spans
                if page_start < end and page_end > start
            ]

            if overlapping_pages:
                # Preserve every page containing this chunk.
                metadata["page_refs"] = sorted(set(overlapping_pages))
                metadata["page"] = overlapping_pages[0]

                # Keep the existing fields for backward compatibility.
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
