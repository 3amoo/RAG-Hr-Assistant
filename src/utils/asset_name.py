import os
import re
import unicodedata

_RANDOM_PREFIX = re.compile(r"^[a-z0-9]{12}_(?P<original_name>.+)$")
_INVALID_FILENAME_CHARS = re.compile(r"[^\w. ]")
_WHITESPACE = re.compile(r"\s+")


def build_asset_name_key(original_filename: str) -> str:
    """Return a project-level comparison key without the final extension."""
    original_filename = original_filename or "upload"
    cleaned = _INVALID_FILENAME_CHARS.sub("", original_filename.strip())
    cleaned = cleaned.replace(" ", "_") or "upload"

    # Keep all underscores and dots in the base name; remove only the last suffix.
    name_without_extension = os.path.splitext(cleaned)[0]
    normalized = unicodedata.normalize("NFKC", name_without_extension).casefold()
    normalized = _WHITESPACE.sub("_", normalized).strip(" _")
    return normalized or "upload"


def build_asset_name_key_from_stored_name(stored_name: str) -> str:
    """Extract the original name from the stored 12-char-prefix filename.

    The regular expression removes only the exact random prefix and its first
    separator. It does not split on underscores in the original filename.
    Names not matching the current storage format are treated as legacy
    unprefixed names and normalized as-is.
    """
    stored_name = stored_name or "upload"
    match = _RANDOM_PREFIX.fullmatch(stored_name)
    original_name = match.group("original_name") if match else stored_name
    return build_asset_name_key(original_name)