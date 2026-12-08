import json
import logging

_audit_logger = logging.getLogger("uvicorn.error")


def audit_answer_event(
    request,
    *,
    project_id,
    department_id,
    conversation_id,
    generation_id,
    result,
    latency_ms: float,
) -> None:
    """One structured line per answer request. No question/answer/prompt text."""
    state = getattr(request, "state", None)
    event = {
        "event": "rag_answer",
        "request_id": getattr(state, "request_id", None),
        "project_id": project_id,
        "department_id": department_id,
        "conversation_id": str(conversation_id) if conversation_id else None,
        "generation_id": str(generation_id) if generation_id else None,
        "citation_chunk_ids": [c.chunk_id for c in (result.citations or [])],
        "low_confidence": result.low_confidence,
        "confidence_reason": result.confidence_reason,
        "answer_status": getattr(result, "answer_status", None),
        "upstream_error": result.upstream_error,
        "latency_ms": round(latency_ms, 1),
    }
    _audit_logger.info(json.dumps(event, ensure_ascii=False))
