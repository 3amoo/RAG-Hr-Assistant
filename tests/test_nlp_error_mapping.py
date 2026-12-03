from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
import routes.nlp as nlp_routes
from controllers import NLPController
from helpers.config import get_settings
from stores.llm.templates.template_parser import TemplateParser

from fakes import FakeEmbedding, FakeGeneration, FakeProject, FakeVectorDB, document


client = TestClient(main.app)


class FailingEmbedding(FakeEmbedding):
    async def embed_text(self, text, document_type=None):
        return None


class _ProjectModel:
    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def get_project_or_create_one(self, project_id):
        return SimpleNamespace(project_id=project_id, active_generation_id="gen-1")


def _install(monkeypatch, *, generation_client, embedding_client, vectordb_client):
    monkeypatch.setattr(get_settings(), "API_KEY", "")
    monkeypatch.setattr(main.app, "db_client", object(), raising=False)
    monkeypatch.setattr(main.app, "generation_client", generation_client, raising=False)
    monkeypatch.setattr(main.app, "embedding_client", embedding_client, raising=False)
    monkeypatch.setattr(main.app, "vectordb_client", vectordb_client, raising=False)
    monkeypatch.setattr(
        main.app,
        "template_parser",
        TemplateParser(language="en", default_language="en"),
        raising=False,
    )
    monkeypatch.setattr(nlp_routes, "ProjectModel", _ProjectModel)


def test_answer_route_maps_upstream_error_to_502(monkeypatch):
    _install(
        monkeypatch,
        generation_client=FakeGeneration(answer=""),
        embedding_client=FakeEmbedding(),
        vectordb_client=FakeVectorDB([document("Relevant text.", 0.9)]),
    )

    response = client.post("/api/v1/nlp/index/answer/1", json={"text": "Question?"})

    assert response.status_code == 502
    body = response.json()
    assert body["signal"] == "rag_answer_error"
    assert body["upstream_error"] == "generation_failed"
    assert body["low_confidence"] is False
    assert body["citations"] == []


def test_search_route_maps_embedding_failure_to_502(monkeypatch):
    _install(
        monkeypatch,
        generation_client=FakeGeneration(),
        embedding_client=FailingEmbedding(),
        vectordb_client=FakeVectorDB([]),
    )

    response = client.post("/api/v1/nlp/index/search/1", json={"text": "Question?"})

    assert response.status_code == 502
    assert response.json()["signal"] == "vectordb_search_error"


def test_search_route_keeps_no_matches_as_400(monkeypatch):
    _install(
        monkeypatch,
        generation_client=FakeGeneration(),
        embedding_client=FakeEmbedding(),
        vectordb_client=FakeVectorDB([]),
    )

    response = client.post("/api/v1/nlp/index/search/1", json={"text": "Question?"})

    assert response.status_code == 400
    assert response.json()["signal"] == "vectordb_search_error"

@pytest.mark.asyncio
async def test_search_contract_distinguishes_upstream_from_empty():
    failed_result = await NLPController(
        vectordb_client=FakeVectorDB([]),
        generation_client=FakeGeneration(),
        embedding_client=FailingEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    ).search_vector_db_collection(
        FakeProject(), "Question?", generation_id="gen-1"
    )

    empty_result = await NLPController(
        vectordb_client=FakeVectorDB([]),
        generation_client=FakeGeneration(),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    ).search_vector_db_collection(
        FakeProject(), "Question?", generation_id="gen-1"
    )

    assert failed_result is None
    assert empty_result == []