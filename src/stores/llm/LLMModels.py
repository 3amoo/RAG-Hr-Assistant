from pydantic import BaseModel


class GenerationResult(BaseModel):
    text: str
    finish_reason: str | None = None
    truncated: bool = False


def normalize_finish_reason(value) -> str | None:
    if value is None:
        return None

    if hasattr(value, "name"):
        value = value.name
    elif hasattr(value, "value"):
        value = value.value

    text = str(value).strip()
    if not text:
        return None

    return text.rsplit(".", 1)[-1].upper()


def is_truncated_finish_reason(value) -> bool:
    reason = normalize_finish_reason(value)
    return reason in {
        "LENGTH",
        "MAX_TOKENS",
        "MAX_OUTPUT_TOKENS",
        "MAX_TOKENS_REACHED",
    }