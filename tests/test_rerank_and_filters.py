from datetime import date

import pytest
from pydantic import ValidationError

from controllers import NLPController
from models.db_schemes import RetrievedDocument
from routes.schemes.nlp import SearchRequest
from stores.llm.templates.template_parser import TemplateParser

from fakes import FakeEmbedding, FakeGeneration, FakeProject, FakeVectorDB


def test_rerank_prefers_query_term_overlap():
    documents = [
        RetrievedDocument(
            text="Annual leave and public holidays",
            score=0.9,
            chunk_id=1,
        ),
        RetrievedDocument(
            text="Harassment reporting and HR-17 escalation",
            score=0.8,
            chunk_id=2,
        ),
    ]

    ranked = NLPController._rerank_documents("HR-17 harassment", documents)

    assert [document.chunk_id for document in ranked] == [2, 1]
    assert [document.score for document in ranked] == [0.8, 0.9]


def test_rerank_keeps_every_candidate_and_its_metadata():
    documents = [
        RetrievedDocument(
            text=f"Policy text {index}",
            score=score,
            chunk_id=index,
            metadata={"section": f"HR-{index:02d}", "language": "en"},
        )
        for index, score in enumerate((0.7, 0.6, 0.5), start=1)
    ]

    ranked = NLPController._rerank_documents("leave policy", documents)

    assert len(ranked) == len(documents)
    assert sorted(document.chunk_id for document in ranked) == [1, 2, 3]
    assert sorted(document.score for document in ranked) == [0.5, 0.6, 0.7]
    assert {
        (document.chunk_id, document.metadata["section"]) for document in ranked
    } == {(1, "HR-01"), (2, "HR-02"), (3, "HR-03")}


@pytest.mark.asyncio
async def test_controller_requests_wider_candidates_when_rerank_is_enabled(monkeypatch):
    vectordb = FakeVectorDB([])
    controller = NLPController(
        vectordb_client=vectordb,
        generation_client=FakeGeneration(),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    )
    monkeypatch.setattr(controller.app_settings, "RERANK_ENABLED", True)
    monkeypatch.setattr(controller.app_settings, "RERANK_CANDIDATE_LIMIT", 20)

    await controller.search_vector_db_collection(
        FakeProject(),
        "leave policy",
        limit=5,
        generation_id="gen-1",
        department_id=1,
    )

    assert vectordb.search_calls[0]["limit"] == 20


def test_search_request_accepts_optional_metadata_filters():
    request = SearchRequest(
        text="policy question",
        department_id=1,
        language="ar",
        doc_type="  policy  ",
        as_of="2026-12-01",
    )

    assert request.language == "ar"
    assert request.doc_type == "policy"
    assert request.as_of == date(2026, 12, 1)


def test_search_request_rejects_unknown_language():
    with pytest.raises(ValidationError):
        SearchRequest(
            text="policy question",
            department_id=1,
            language="fr",
        )


@pytest.mark.asyncio
async def test_controller_passes_filters_and_query_text_to_provider():
    vectordb = FakeVectorDB([])
    controller = NLPController(
        vectordb_client=vectordb,
        generation_client=FakeGeneration(),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    )

    await controller.search_vector_db_collection(
        FakeProject(),
        "HR-17 harassment",
        generation_id="gen-1",
        department_id=1,
        language="ar",
        doc_type="policy",
        as_of="2026-12-01",
    )

    call = vectordb.search_calls[0]
    assert call["query_text"] == "HR-17 harassment"
    assert call["language"] == "ar"
    assert call["doc_type"] == "policy"
    assert call["as_of"] == "2026-12-01"
    assert call["department_id"] == 1


def test_search_request_treats_blank_doc_type_as_none():
    request = SearchRequest(
        text="policy question",
        department_id=1,
        doc_type="   ",
    )

    assert request.doc_type is None
