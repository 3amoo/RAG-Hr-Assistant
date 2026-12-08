import json
import logging
from types import SimpleNamespace

from helpers.audit import audit_answer_event


def test_answer_audit_is_structured_and_omits_content(caplog):
    request = SimpleNamespace(state=SimpleNamespace(request_id="req-1"))
    result = SimpleNamespace(
        citations=[SimpleNamespace(chunk_id=7)],
        low_confidence=True,
        confidence_reason="model_refusal",
        answer_status="limited",
        upstream_error=None,
        answer="private answer text",
        question="private question text",
    )

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        audit_answer_event(
            request,
            project_id=1,
            department_id=2,
            conversation_id=3,
            generation_id=4,
            result=result,
            latency_ms=12.345,
        )

    event = json.loads(caplog.records[-1].message)
    assert event["event"] == "rag_answer"
    assert event["request_id"] == "req-1"
    assert event["citation_chunk_ids"] == [7]
    assert event["answer_status"] == "limited"
    assert event["latency_ms"] == 12.3
    assert "private" not in caplog.text
