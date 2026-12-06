def build_chunk_embedding_text(text: str, metadata: dict | None) -> str:
    metadata = metadata or {}
    title = str(metadata.get("title") or metadata.get("source") or "").strip()
    section = str(metadata.get("section") or "").strip()

    parts = [value for value in (title, section) if value]
    if not parts:
        return text

    return " > ".join(parts) + "\n" + text