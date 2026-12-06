import hashlib
import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")


def normalize_chunk_text(text: str) -> str:
    """Normalize formatting differences for duplicate detection only.

    NFKC handles compatibility characters, including Arabic presentation forms.
    Whitespace is collapsed. Letter case is kept because case can matter in
    abbreviations, codes, and policy identifiers.
    """
    normalized = unicodedata.normalize("NFKC", text or "")
    return _WHITESPACE.sub(" ", normalized).strip()


def compute_chunk_hash(text: str) -> str:
    normalized = normalize_chunk_text(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
