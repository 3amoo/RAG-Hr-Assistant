import asyncio
import importlib
from types import SimpleNamespace

import pytest

from controllers import NLPController
from stores.llm.templates.template_parser import TemplateParser

from fakes import FakeEmbedding, FakeGeneration, FakeProject, FakeVectorDB, document


class SlowGeneration(FakeGeneration):
    async def generate_text(self, prompt, chat_history=None):
        await asyncio.sleep(5)
        return "too late"


class SlowEmbedding(FakeEmbedding):
    async def embed_text(self, text, document_type=None):
        await asyncio.sleep(5)
        return [[0.1] * self.embedding_size]


def _short_timeout_settings():
    return SimpleNamespace(
        MIN_RETRIEVAL_SCORE=0.25,
        LLM_REQUEST_TIMEOUT_SECONDS=0.01,
    )


def _controller(*, generation_client=None, embedding_client=None):
    controller = NLPController(
        vectordb_client=FakeVectorDB([document("Relevant text.", 0.9)]),
        generation_client=generation_client or FakeGeneration(),
        embedding_client=embedding_client or FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    )
    controller.app_settings = _short_timeout_settings()
    return controller


@pytest.mark.asyncio
async def test_generation_timeout_is_upstream_error():
    controller = _controller(generation_client=SlowGeneration())

    result = await controller.answer_rag_question(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result.upstream_error == "generation_failed"
    assert result.low_confidence is None
    assert result.citations == []


@pytest.mark.asyncio
async def test_embedding_timeout_returns_upstream_error():
    controller = _controller(embedding_client=SlowEmbedding())

    result = await controller.search_vector_db_collection(
        FakeProject(), "Question?", generation_id="test-gen", department_id=1
    )

    assert result is None

def test_provider_clients_receive_configured_timeout(monkeypatch):
    recorded = {}

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            recorded["openai"] = kwargs

    class FakeAsyncCohereClient:
        def __init__(self, **kwargs):
            recorded["cohere"] = kwargs

    openai_module = importlib.import_module("stores.llm.providers.OpenAIProvider")
    cohere_module = importlib.import_module("stores.llm.providers.CoHereProvider")
    monkeypatch.setattr(openai_module, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(cohere_module.cohere, "AsyncClient", FakeAsyncCohereClient)

    openai_module.OpenAIProvider(api_key="test-key", request_timeout_seconds=12.5)
    cohere_module.CoHereProvider(api_key="test-key", request_timeout_seconds=12.5)

    assert recorded["openai"]["timeout"] == 12.5
    assert recorded["openai"]["max_retries"] == 1
    assert recorded["cohere"]["timeout"] == 12.5
    assert recorded["cohere"]["max_retries"] == 1
