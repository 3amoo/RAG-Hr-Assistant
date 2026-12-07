import pytest

from controllers import NLPController
from stores.llm.templates.template_parser import TemplateParser

from fakes import (
    FakeEmbedding,
    FakeGeneration,
    FakeProject,
    FakeVectorDB,
    document,
)
import json


def _answer_json(
    chunk_id=7,
    text="Here is the answer.",
    refusal=False,
):
    return json.dumps({
        "answer": text,
        "citation_chunk_ids": [chunk_id],
        "refusal": refusal,
    })

LANGUAGES = ["en", "ar"]


def make_controller(documents, answer="Here is the answer.", language="en"):
    if isinstance(answer, str) and not answer.lstrip().startswith("{") and answer != "":
        answer = _answer_json(text=answer)
    return NLPController(
        vectordb_client=FakeVectorDB(documents),
        generation_client=FakeGeneration(answer),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language=language, default_language="en"),
    )


def _assert_refusal(result):
    assert result.low_confidence is True
    assert result.citations == []
    assert result.answer
    assert result.answer != "Here is the answer."


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_answer_has_citations_and_is_not_low_confidence(language):
    documents = [
        document(
            "Annual leave is 25 days.",
            0.8,
            chunk_id=7,
            metadata={
                "source": "leave-policy.txt",
                "page": 2,
                "doc_type": "POLICY",
                "section": "Annual Leave",
                "effective_date": "2025-01-01",
                "language": "en",
            },
        )
    ]

    vectordb = FakeVectorDB(documents)
    controller = NLPController(
        vectordb_client=vectordb,
        generation_client=FakeGeneration(_answer_json(chunk_id=7)),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language=language, default_language="en"),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "How many leave days?", generation_id="test-gen", department_id=1
    )

    assert len(vectordb.search_calls) == 1
    call = vectordb.search_calls[0]
    assert call["collection_name"] == "vectors_1024_1"
    assert call["vector"] == [0.1] * 1024
    assert call["limit"] == 10
    assert call["generation_id"] == "test-gen"
    assert call["department_id"] == 1
    assert call["project_id"] == 1

    assert result.answer == "Here is the answer."
    assert result.low_confidence is False
    assert len(result.citations) == 1
    citation = result.citations[0]
    assert citation.chunk_id == 7
    assert citation.asset_name == "leave-policy.txt"
    assert citation.page == 2
    assert citation.doc_type == "POLICY"
    assert citation.section == "Annual Leave"
    assert citation.effective_date == "2025-01-01"
    assert citation.language == "en"
    assert citation.score == 0.8
    assert citation.quote == "Annual leave is 25 days."


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_below_threshold_is_refused_without_citations(language):
    documents = [document("Weak match.", 0.1)]

    result = await make_controller(documents, language=language).answer_rag_question(
        FakeProject(), "Unrelated question?", generation_id="test-gen", department_id=1
    )

    _assert_refusal(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_no_retrieval_is_refused(language):
    result = await make_controller([], language=language).answer_rag_question(
        FakeProject(), "Anything?", generation_id="test-gen", department_id=1
    )

    _assert_refusal(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_generation_failure_is_upstream_error(language):
    class _NoneGeneration(FakeGeneration):
        async def generate_text(self, prompt, chat_history=None):
            return None

    controller = NLPController(
        vectordb_client=FakeVectorDB([document("Relevant text.", 0.9, chunk_id=1)]),
        generation_client=_NoneGeneration(),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language=language, default_language="en"),
    )
    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.upstream_error == "generation_failed"
    assert result.low_confidence is None
    assert result.citations == []
    assert result.answer == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_truncated_generation_is_refused(language):
    result = await make_controller(
        [document("Relevant text.", 0.9, chunk_id=1)],
        answer=FakeGeneration(
            answer='{"answer":"partial","citation_chunk_ids":[1],"refusal":false}',
            finish_reason="MAX_TOKENS",
            truncated=True,
        ).result,
        language=language,
    ).answer_rag_question(FakeProject(), "Question?", generation_id="test-gen", department_id=1)

    assert result.low_confidence is True
    assert result.citations == []
    assert result.confidence_reason == "generation_truncated"
    assert result.upstream_error is None


@pytest.mark.asyncio
async def test_unknown_citation_id_refuses_whole_response():
    result = await make_controller(
        [document("Relevant text.", 0.9, chunk_id=1)],
        answer=json.dumps({"answer": "ok", "citation_chunk_ids": [999], "refusal": False}),
    ).answer_rag_question(FakeProject(), "Question?", generation_id="test-gen", department_id=1)

    assert result.low_confidence is True
    assert result.citations == []
    assert result.confidence_reason == "citation_id_not_in_retrieved_context"

# --- Part 6 completion: structured parsing / citation validation matrix ---

def _docs_three():
    return [
        document("Policy A.", 0.9, chunk_id=10, metadata={"source": "a.txt"}),
        document("Policy B.", 0.8, chunk_id=20, metadata={"source": "b.txt"}),
        document("Policy C.", 0.7, chunk_id=30, metadata={"source": "c.txt"}),
    ]


@pytest.mark.asyncio
async def test_valid_multiple_selected_ids_return_only_selected_citations_in_order():
    docs = _docs_three()
    controller = make_controller(
        docs,
        answer=json.dumps({"answer": "A and C.", "citation_chunk_ids": [30, 10], "refusal": False}),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is False
    assert result.confidence_reason == "retrieval_threshold_and_citation_ids_valid"
    assert [c.chunk_id for c in result.citations] == [30, 10]
    assert [c.asset_name for c in result.citations] == ["c.txt", "a.txt"]


@pytest.mark.asyncio
async def test_duplicate_citation_ids_are_deduped_without_duplicate_citations():
    docs = _docs_three()
    controller = make_controller(
        docs,
        answer=json.dumps({"answer": "A.", "citation_chunk_ids": [10, 10, 10], "refusal": False}),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is False
    assert [c.chunk_id for c in result.citations] == [10]


@pytest.mark.asyncio
async def test_subset_selection_does_not_return_all_top_k_chunks():
    docs = _docs_three()
    controller = make_controller(
        docs,
        answer=json.dumps({"answer": "Only B.", "citation_chunk_ids": [20], "refusal": False}),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is False
    assert len(result.citations) == 1
    assert result.citations[0].chunk_id == 20
    assert {d.chunk_id for d in docs} == {10, 20, 30}  # guard test setup


@pytest.mark.asyncio
async def test_unknown_id_rejects_whole_response_without_fallback_to_all_retrieved():
    docs = _docs_three()
    controller = make_controller(
        docs,
        answer=json.dumps({"answer": "Mixed.", "citation_chunk_ids": [10, 999], "refusal": False}),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is True
    assert result.citations == []
    assert result.confidence_reason == "citation_id_not_in_retrieved_context"


@pytest.mark.parametrize(
    "payload,reason",
    [
        ({"answer": "ok", "citation_chunk_ids": ["123"], "refusal": False}, "invalid_citation_id_type"),
        ({"answer": "ok", "citation_chunk_ids": [True], "refusal": False}, "invalid_citation_id_type"),
        ({"answer": "ok", "citation_chunk_ids": [123.0], "refusal": False}, "invalid_citation_id_type"),
        ({"answer": "ok", "citation_chunk_ids": [1, "123"], "refusal": False}, "invalid_citation_id_type"),
        ({"answer": "ok", "citation_chunk_ids": [], "refusal": False}, "no_selected_citations"),
        ({"answer": "ok", "refusal": False}, "no_selected_citations"),
        ({"answer": "ok", "citation_chunk_ids": "1", "refusal": False}, "no_selected_citations"),
        ({"answer": "ok", "citation_chunk_ids": {"id": 1}, "refusal": False}, "no_selected_citations"),
    ],
)
@pytest.mark.asyncio
async def test_invalid_citation_ids_or_shape_refuse_whole_response(payload, reason):
    controller = make_controller(
        [document("Relevant text.", 0.9, chunk_id=1)],
        answer=json.dumps(payload),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is True
    assert result.citations == []
    assert result.confidence_reason == reason
    assert result.upstream_error is None


@pytest.mark.parametrize(
    "raw,reason",
    [
        ("not json", "invalid_json"),
        ("```json\n{\"answer\":\"ok\",\"citation_chunk_ids\":[1],\"refusal\":false}\n```", "invalid_json"),
        ('{"answer":"ok","citation_chunk_ids":[1],"refusal":false} trailing text', "invalid_json"),
        ('note: {"answer":"ok","citation_chunk_ids":[1],"refusal":false}', "invalid_json"),
        ('[{"answer":"ok","citation_chunk_ids":[1],"refusal":false}]', "invalid_json_object"),
        ('{"citation_chunk_ids":[1],"refusal":false}', "empty_answer"),
        ('{"answer":"","citation_chunk_ids":[1],"refusal":false}', "empty_answer"),
        ('{"answer":"   ","citation_chunk_ids":[1],"refusal":false}', "empty_answer"),
        ('{"answer":123,"citation_chunk_ids":[1],"refusal":false}', "empty_answer"),
        ("", "empty_generation"),
        ("   ", "empty_generation"),
        ("null", "invalid_json_object"),
    ],
)
@pytest.mark.asyncio
async def test_invalid_generation_payloads_are_refused(raw, reason):
    # Build controller directly to avoid make_controller's convenience wrapping.
    controller = NLPController(
        vectordb_client=FakeVectorDB([document("Relevant text.", 0.9, chunk_id=1)]),
        generation_client=FakeGeneration(raw),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is True
    assert result.citations == []
    assert result.confidence_reason == reason
    assert result.upstream_error is None


@pytest.mark.asyncio
async def test_completed_invalid_payload_is_not_upstream_error():
    # Completed-but-invalid model output must be a reasoned refusal, not an upstream failure.
    controller = NLPController(
        vectordb_client=FakeVectorDB([document("Relevant text.", 0.9, chunk_id=1)]),
        generation_client=FakeGeneration("definitely not json"),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is True
    assert result.upstream_error is None
    assert result.confidence_reason == "invalid_json"


@pytest.mark.asyncio
async def test_generation_timeout_becomes_upstream_error_not_refusal():
    # Uses the real controller timeout mechanism (asyncio.wait_for).
    class _Slow(FakeGeneration):
        async def generate_text(self, prompt, chat_history=None):
            import asyncio
            await asyncio.sleep(5)
            return self.result

    controller = NLPController(
        vectordb_client=FakeVectorDB([document("Relevant text.", 0.9, chunk_id=1)]),
        generation_client=_Slow(),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    )
    controller.app_settings.LLM_REQUEST_TIMEOUT_SECONDS = 0.01

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.upstream_error == "generation_failed"
    assert result.low_confidence is None
    assert result.confidence_reason is None
    assert result.citations == []


@pytest.mark.asyncio
async def test_model_refusal_without_citations_is_valid():
    controller = make_controller(
        [document("Relevant text.", 0.9, chunk_id=1)],
        answer=json.dumps({
            "answer": "The requested value is not specified.",
            "citation_chunk_ids": [],
            "refusal": True,
        }),
    )

    result = await controller.answer_rag_question(
        FakeProject(),
        "What is the value?",
        generation_id="test-gen",
        department_id=1,
    )

    assert result.low_confidence is True
    assert result.confidence_reason == "model_refusal"
    assert result.answer == "The requested value is not specified."
    assert result.citations == []
    assert result.upstream_error is None


@pytest.mark.asyncio
async def test_model_refusal_can_include_supporting_citations():
    controller = make_controller(
        [document("No fixed rate is specified.", 0.9, chunk_id=1)],
        answer=json.dumps({
            "answer": "The document does not specify a fixed rate.",
            "citation_chunk_ids": [1],
            "refusal": True,
        }),
    )

    result = await controller.answer_rag_question(
        FakeProject(),
        "What is the rate?",
        generation_id="test-gen",
        department_id=1,
    )

    assert result.low_confidence is True
    assert result.confidence_reason == "model_refusal"
    assert [citation.chunk_id for citation in result.citations] == [1]


@pytest.mark.asyncio
async def test_model_refusal_with_unknown_citation_is_rejected():
    controller = make_controller(
        [document("Relevant text.", 0.9, chunk_id=1)],
        answer=json.dumps({
            "answer": "The requested value is not specified.",
            "citation_chunk_ids": [999],
            "refusal": True,
        }),
    )

    result = await controller.answer_rag_question(
        FakeProject(),
        "What is the value?",
        generation_id="test-gen",
        department_id=1,
    )

    assert result.low_confidence is True
    assert result.citations == []
    assert result.confidence_reason == "citation_id_not_in_retrieved_context"


@pytest.mark.asyncio
async def test_missing_refusal_flag_is_rejected():
    controller = make_controller(
        [document("Relevant text.", 0.9, chunk_id=1)],
        answer=json.dumps({
            "answer": "Here is the answer.",
            "citation_chunk_ids": [1],
        }),
    )

    result = await controller.answer_rag_question(
        FakeProject(),
        "Question?",
        generation_id="test-gen",
        department_id=1,
    )

    assert result.low_confidence is True
    assert result.citations == []
    assert result.confidence_reason == "invalid_refusal_flag"
