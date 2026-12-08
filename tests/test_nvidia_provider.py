
from types import SimpleNamespace

import pytest

from stores.llm.LLMEnums import DocumentTypeEnum
from stores.llm.providers.NvidiaProvider import NvidiaProvider


class _Embeddings:
    def __init__(self):
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            data=[
                SimpleNamespace(embedding=[0.1, 0.2])
                for _ in kwargs["input"]
            ]
        )


class _Client:
    def __init__(self):
        self.embeddings = _Embeddings()


@pytest.mark.asyncio
async def test_embed_text_sends_nvidia_input_type_for_documents_and_queries():
    provider = NvidiaProvider(api_key="test-key")
    provider.set_embedding_model("nvidia/nemotron-3.5-embed-1b", 2)
    provider.client = _Client()

    await provider.embed_text(
        ["policy chunk one", "policy chunk two"],
        document_type=DocumentTypeEnum.DOCUMENT.value,
    )
    await provider.embed_text(
        "policy question",
        document_type=DocumentTypeEnum.QUERY.value,
    )
    await provider.embed_text("no explicit type")

    document_call, query_call, default_call = provider.client.embeddings.calls

    assert document_call["extra_body"] == {"input_type": "passage"}
    assert document_call["input"] == ["policy chunk one", "policy chunk two"]
    assert document_call["dimensions"] == 2

    assert query_call["extra_body"] == {"input_type": "query"}
    assert query_call["input"] == ["policy question"]

    # A missing document_type must not silently become a query embedding.
    assert default_call["extra_body"] == {"input_type": "passage"}