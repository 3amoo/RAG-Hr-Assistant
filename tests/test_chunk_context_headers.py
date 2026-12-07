from types import SimpleNamespace

import pytest

from controllers.NLPController import NLPController


class FakeEmbeddingClient:
    embedding_size = 3

    def __init__(self):
        self.calls = []

    async def embed_text(self, text, document_type=None):
        self.calls.append(
            {
                "text": text,
                "document_type": document_type,
            }
        )
        return [[0.1, 0.2, 0.3] for _ in text]


class FakeVectorDB:
    default_vector_size = 3

    def __init__(self):
        self.inserted = None

    async def create_collection(self, **kwargs):
        return True

    async def insert_many(self, **kwargs):
        self.inserted = kwargs
        return len(kwargs["record_ids"])


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_context_headers_only_change_embedding_input(enabled):
    embedding_client = FakeEmbeddingClient()
    vector_db = FakeVectorDB()

    controller = NLPController(
        vectordb_client=vector_db,
        generation_client=None,
        embedding_client=embedding_client,
        template_parser=None,
    )

    controller.app_settings = SimpleNamespace(
        CHUNK_CONTEXT_HEADER=enabled,
        LLM_REQUEST_TIMEOUT_SECONDS=5,
    )

    chunks = [
        SimpleNamespace(
            chunk_text="Employees may carry over five unused leave days.",
            chunk_metadata={
                "source": "HR Policy.pdf",
                "section": "Annual Leave",
                "page": 3,
            },
        ),
        SimpleNamespace(
            chunk_text="Leave requests require manager approval.",
            chunk_metadata={
                "source": "HR Policy.pdf",
                "section": "Leave Requests",
                "page": 4,
            },
        ),
    ]

    original_texts = [chunk.chunk_text for chunk in chunks]
    original_metadata = [chunk.chunk_metadata for chunk in chunks]

    result = await controller.index_into_vector_db(
        project=SimpleNamespace(project_id=1),
        chunks=chunks,
        chunks_ids=[10, 11],
        generation_id="test-generation",
    )

    assert result is True

    expected_embedding_texts = (
        [
            "HR Policy.pdf > Annual Leave\n"
            "Employees may carry over five unused leave days.",
            "HR Policy.pdf > Leave Requests\n"
            "Leave requests require manager approval.",
        ]
        if enabled
        else original_texts
    )

    assert embedding_client.calls[0]["text"] == expected_embedding_texts

    # Vector records retain original chunk text.
    assert vector_db.inserted["texts"] == original_texts

    # Metadata used by citations remains unchanged.
    assert vector_db.inserted["metadata"] == original_metadata
    assert vector_db.inserted["record_ids"] == [10, 11]