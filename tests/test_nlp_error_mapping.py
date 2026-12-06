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


class _DepartmentModel:
    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def is_department_assignable(self, department_id):
        return int(department_id) == 1

class _Conversation:
    conversation_id = __import__('uuid').UUID('00000000-0000-0000-0000-000000000001')
    department_id = 1

class _ConversationModel:
    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def create_conversation(self, project_id, department_id):
        return _Conversation()

    async def create_conversation_with_turn(
        self, project_id, department_id, user_text, assistant_text
    ):
        return _Conversation()

    async def get_conversation(self, conversation_id, project_id):
        return _Conversation()

    async def get_recent_messages(self, conversation_id, limit=8):
        return []

    async def append_turn(self, conversation_id, user_text, assistant_text):
        return None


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
    monkeypatch.setattr(nlp_routes, "DepartmentModel", _DepartmentModel)
    monkeypatch.setattr(nlp_routes, "ConversationModel", _ConversationModel)


def test_answer_route_maps_upstream_error_to_502(monkeypatch):
    # Provider transport failure (None) is an upstream error.
    class _NoneGeneration(FakeGeneration):
        async def generate_text(self, prompt, chat_history=None):
            return None

    _install(
        monkeypatch,
        generation_client=_NoneGeneration(),
        embedding_client=FakeEmbedding(),
        vectordb_client=FakeVectorDB([document("Relevant text.", 0.9, chunk_id=1)]),
    )

    response = client.post(
        "/api/v1/nlp/index/answer/1", json={"text": "Question?", "department_id": 1}
    )

    assert response.status_code == 502
    body = response.json()
    assert body["signal"] == "rag_answer_error"
    assert body["upstream_error"] == "generation_failed"
    assert body["low_confidence"] is None
    assert body["citations"] == []


def test_search_route_maps_embedding_failure_to_502(monkeypatch):
    _install(
        monkeypatch,
        generation_client=FakeGeneration(),
        embedding_client=FailingEmbedding(),
        vectordb_client=FakeVectorDB([]),
    )

    response = client.post(
        "/api/v1/nlp/index/search/1", json={"text": "Question?", "department_id": 1}
    )

    assert response.status_code == 502
    assert response.json()["signal"] == "vectordb_search_error"


def test_search_route_keeps_no_matches_as_400(monkeypatch):
    _install(
        monkeypatch,
        generation_client=FakeGeneration(),
        embedding_client=FakeEmbedding(),
        vectordb_client=FakeVectorDB([]),
    )

    response = client.post(
        "/api/v1/nlp/index/search/1", json={"text": "Question?", "department_id": 1}
    )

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
        FakeProject(), "Question?", generation_id="gen-1", department_id=1
    )

    empty_result = await NLPController(
        vectordb_client=FakeVectorDB([]),
        generation_client=FakeGeneration(),
        embedding_client=FakeEmbedding(),
        template_parser=TemplateParser(language="en", default_language="en"),
    ).search_vector_db_collection(
        FakeProject(), "Question?", generation_id="gen-1", department_id=1
    )

    assert failed_result is None
    assert empty_result == []