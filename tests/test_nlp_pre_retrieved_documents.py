
import json

import pytest

from controllers import NLPController
from stores.llm.templates.template_parser import TemplateParser

from fakes import FakeGeneration, FakeProject, FakeVectorDB, document


class CountingEmbedding:
    embedding_size = 1024

    def __init__(self):
        self.calls = []

    async def embed_text(self, text, document_type=None):
        self.calls.append({
            "text": text,
            "document_type": document_type,
        })
        return [[0.1] * self.embedding_size]


def make_controller(documents, answer):
    vectordb = FakeVectorDB(documents)
    embedding = CountingEmbedding()

    controller = NLPController(
        vectordb_client=vectordb,
        generation_client=FakeGeneration(answer),
        embedding_client=embedding,
        template_parser=TemplateParser(
            language="en",
            default_language="en",
        ),
    )

    return controller, vectordb, embedding


@pytest.mark.asyncio
async def test_pre_retrieved_documents_bypass_embedding_and_search():
    supplied_documents = [
        document(
            "Annual leave is 25 days.",
            0.9,
            chunk_id=10,
            metadata={"source": "leave_policy.txt"},
        ),
        document(
            "Employees can carry forward five days.",
            0.8,
            chunk_id=20,
            metadata={"source": "leave_policy.txt"},
        ),
    ]

    answer = json.dumps({
        "answer": "Employees can carry forward five days.",
        "citation_chunk_ids": [20],
        "refusal": False,
    })

    controller, vectordb, embedding = make_controller(
        [],
        answer,
    )

    result = await controller.answer_rag_question(
        project=FakeProject(),
        query="How many days can be carried forward?",
        generation_id="test-generation",
        department_id=1,
        retrieved_documents=supplied_documents,
    )

    assert embedding.calls == []
    assert vectordb.search_calls == []

    assert result.low_confidence is False
    assert [citation.chunk_id for citation in result.citations] == [20]


@pytest.mark.asyncio
async def test_empty_pre_retrieved_list_does_not_trigger_new_search():
    controller, vectordb, embedding = make_controller(
        [],
        json.dumps({
            "answer": "Unexpected answer",
            "citation_chunk_ids": [10],
            "refusal": False,
        }),
    )

    result = await controller.answer_rag_question(
        project=FakeProject(),
        query="Unknown question?",
        generation_id="test-generation",
        department_id=1,
        retrieved_documents=[],
    )

    assert embedding.calls == []
    assert vectordb.search_calls == []

    assert result.low_confidence is True
    assert result.citations == []


@pytest.mark.asyncio
async def test_none_still_uses_normal_retrieval():
    retrieved = [
        document(
            "Annual leave is 25 days.",
            0.9,
            chunk_id=10,
            metadata={"source": "leave_policy.txt"},
        )
    ]

    answer = json.dumps({
        "answer": "Annual leave is 25 days.",
        "citation_chunk_ids": [10],
        "refusal": False,
    })

    controller, vectordb, embedding = make_controller(
        retrieved,
        answer,
    )

    result = await controller.answer_rag_question(
        project=FakeProject(),
        query="How many annual leave days?",
        generation_id="test-generation",
        department_id=1,
    )

    assert len(embedding.calls) == 1
    assert len(vectordb.search_calls) == 1

    assert result.low_confidence is False
    assert [citation.chunk_id for citation in result.citations] == [10]
