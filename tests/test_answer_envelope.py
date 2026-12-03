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


LANGUAGES = ["en", "ar"]


def make_controller(documents, answer="Here is the answer.", language="en"):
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
            metadata={"source": "leave-policy.txt", "page": 2, "doc_type": "POLICY"},
        )
    ]

    vectordb = FakeVectorDB(documents)
    controller = NLPController(
        vectordb_client=vectordb,
        generation_client=FakeGeneration(),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language=language, default_language="en"),
    )

    result = await controller.answer_rag_question(
        FakeProject(), "How many leave days?", generation_id="test-gen"
    )

    assert len(vectordb.search_calls) == 1
    call = vectordb.search_calls[0]
    assert call["collection_name"] == "vectors_1024_1"
    assert call["vector"] == [0.1] * 1024
    assert call["limit"] == 10
    assert call["generation_id"] == "test-gen"

    assert result.answer == "Here is the answer."
    assert result.low_confidence is False
    assert len(result.citations) == 1
    citation = result.citations[0]
    assert citation.chunk_id == 7
    assert citation.asset_name == "leave-policy.txt"
    assert citation.page == 2
    assert citation.doc_type == "POLICY"
    assert citation.score == 0.8
    assert citation.quote == "Annual leave is 25 days."


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_below_threshold_is_refused_without_citations(language):
    documents = [document("Weak match.", 0.1)]

    result = await make_controller(documents, language=language).answer_rag_question(
        FakeProject(), "Unrelated question?", generation_id="test-gen"
    )

    _assert_refusal(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_no_retrieval_is_refused(language):
    result = await make_controller([], language=language).answer_rag_question(
        FakeProject(), "Anything?", generation_id="test-gen"
    )

    _assert_refusal(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_generation_failure_is_upstream_error(language):
    result = await make_controller(
        [document("Relevant text.", 0.9)], answer="", language=language
    ).answer_rag_question(FakeProject(), "Question?", generation_id="test-gen")

    assert result.upstream_error == "generation_failed"
    assert result.low_confidence is False
    assert result.citations == []
    assert result.answer == ""