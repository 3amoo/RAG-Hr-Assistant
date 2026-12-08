import json

import pytest

from controllers.NLPController import NLPController
from stores.llm.templates.template_parser import TemplateParser

from fakes import FakeGeneration, FakeProject, document

def test_collapse_duplicate_hits_keeps_best_hit_and_records_alternatives():
    documents = [
        document(
            "Identical policy text.",
            0.70,
            chunk_id=1,
            metadata={
                "chunk_hash": "abc123",
                "source": "old_handbook.txt",
                "page": 1,
            },
        ),
        document(
            "Identical policy text.",
            0.90,
            chunk_id=2,
            metadata={
                "chunk_hash": "ABC123",
                "source": "new_handbook.txt",
                "page": 4,
            },
        ),
        document(
            "A different chunk.",
            0.50,
            chunk_id=3,
            metadata={"chunk_hash": "def456", "source": "other.txt"},
        ),
        document(
            "No hash available.",
            0.40,
            chunk_id=4,
            metadata={"source": "legacy.txt"},
        ),
    ]

    collapsed = NLPController._collapse_duplicate_hits(documents)

    assert [item.chunk_id for item in collapsed] == [2, 3, 4]
    assert collapsed[0].metadata["source"] == "new_handbook.txt"
    assert collapsed[0].metadata["also_in"] == [
        {
            "chunk_id": 1,
            "source": "old_handbook.txt",
            "page": 1,
            "section": None,
        }
    ]


def test_collapse_does_not_merge_missing_hashes_by_position():
    documents = [
        document("First.", 0.8, chunk_id=10, metadata={}),
        document("Second.", 0.7, chunk_id=11, metadata={}),
    ]

    collapsed = NLPController._collapse_duplicate_hits(documents)

    assert [item.chunk_id for item in collapsed] == [10, 11]

@pytest.mark.asyncio
async def test_answer_citation_exposes_alternative_sources():
    retrieved = [
        document(
            "Identical policy text.",
            0.70,
            chunk_id=1,
            metadata={
                "chunk_hash": "abc123",
                "source": "old_handbook.txt",
                "page": 1,
            },
        ),
        document(
            "Identical policy text.",
            0.90,
            chunk_id=2,
            metadata={
                "chunk_hash": "abc123",
                "source": "new_handbook.txt",
                "page": 4,
            },
        ),
    ]
    generation = FakeGeneration(json.dumps({
        "answer": "Identical policy text.",
        "citation_chunk_ids": [2],
        "refusal": False,
    }))
    controller = NLPController(
        vectordb_client=None,
        generation_client=generation,
        embedding_client=None,
        template_parser=TemplateParser(language="en", default_language="en"),
    )

    result = await controller.answer_rag_question(
        project=FakeProject(),
        query="What is the policy?",
        generation_id="test-generation",
        department_id=1,
        retrieved_documents=retrieved,
    )

    assert [citation.chunk_id for citation in result.citations] == [2]
    assert result.citations[0].asset_name == "new_handbook.txt"
    assert result.citations[0].also_in == [
        {
            "chunk_id": 1,
            "source": "old_handbook.txt",
            "page": 1,
            "section": None,
        }
    ]