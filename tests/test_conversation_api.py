import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
import routes.nlp as nlp_routes
from helpers.config import get_settings
from stores.llm.templates.template_parser import TemplateParser

from fakes import FakeEmbedding, FakeGeneration, FakeVectorDB, document
from stores.llm.LLMModels import GenerationResult


client = TestClient(main.app)

PROJECT_ID = 1
OTHER_PROJECT_ID = 2
DEPT_ID = 1
OTHER_DEPT_ID = 2
CONVERSATION_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
OTHER_PROJECT_CONVERSATION_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")


class _ProjectModel:
    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def get_project_or_create_one(self, project_id):
        return SimpleNamespace(project_id=project_id, active_generation_id="gen-1")


class _DepartmentModel:
    def __init__(self, assignable=None):
        self._assignable = {DEPT_ID, OTHER_DEPT_ID} if assignable is None else set(assignable)

    @classmethod
    async def create_instance(cls, db_client):
        # default: both departments assignable; tests can monkeypatch instance behavior
        return cls()

    async def is_department_assignable(self, department_id):
        return int(department_id) in self._assignable


class FakeConversationModel:
    created = []
    appended = []
    created_with_turn = []
    conversations = {}
    history = {}
    fail_append = False
    fail_create_with_turn = False

    @classmethod
    def reset(cls):
        cls.created = []
        cls.appended = []
        cls.created_with_turn = []
        cls.conversations = {}
        cls.history = {}
        cls.fail_append = False
        cls.fail_create_with_turn = False

    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def create_conversation(self, project_id, department_id):
        conv = SimpleNamespace(
            conversation_id=uuid.uuid4(),
            project_id=project_id,
            department_id=department_id,
        )
        self.created.append({"project_id": project_id, "department_id": department_id})
        self.conversations[conv.conversation_id] = conv
        return conv

    async def create_conversation_with_turn(
        self, project_id, department_id, user_text, assistant_text
    ):
        if self.fail_create_with_turn:
            raise RuntimeError("db failure")
        conv = SimpleNamespace(
            conversation_id=uuid.uuid4(),
            project_id=project_id,
            department_id=department_id,
        )
        self.created_with_turn.append(
            {
                "project_id": project_id,
                "department_id": department_id,
                "user_text": user_text,
                "assistant_text": assistant_text,
                "conversation_id": conv.conversation_id,
            }
        )
        self.conversations[conv.conversation_id] = conv
        # record the turn as history for follow-up assertions
        self.history.setdefault(conv.conversation_id, [])
        self.history[conv.conversation_id].append({"role": "user", "content": user_text})
        self.history[conv.conversation_id].append(
            {"role": "assistant", "content": assistant_text}
        )
        return conv

    async def get_conversation(self, conversation_id, project_id):
        conv = self.conversations.get(conversation_id)
        if conv is None or conv.project_id != project_id:
            return None
        return conv

    async def get_recent_messages(self, conversation_id, limit=8):
        return list(self.history.get(conversation_id, []))[-limit:]

    async def append_turn(self, conversation_id, user_text, assistant_text):
        if self.fail_append:
            raise RuntimeError("db failure")
        self.appended.append(
            {
                "conversation_id": conversation_id,
                "user_text": user_text,
                "assistant_text": assistant_text,
            }
        )
        self.history.setdefault(conversation_id, [])
        self.history[conversation_id].append({"role": "user", "content": user_text})
        self.history[conversation_id].append(
            {"role": "assistant", "content": assistant_text}
        )
        return None


class _Generation:
    enums = type("E", (), {"SYSTEM": type("R", (), {"value": "system"})()})()

    def __init__(self, result):
        self.result = result
        self.calls = []

    def process_text(self, text):
        return text

    def construct_prompt(self, prompt, role):
        return {"role": role, "content": prompt}

    async def generate_text(self, prompt, chat_history=None):
        self.calls.append({"prompt": prompt, "chat_history": list(chat_history or [])})
        return self.result


def _install(monkeypatch, *, generation_result, department_model=None):
    FakeConversationModel.reset()
    monkeypatch.setattr(get_settings(), "API_KEY", "")
    monkeypatch.setattr(main.app, "db_client", object(), raising=False)
    monkeypatch.setattr(
        main.app, "generation_client", _Generation(generation_result), raising=False
    )
    monkeypatch.setattr(main.app, "embedding_client", FakeEmbedding(), raising=False)
    monkeypatch.setattr(
        main.app,
        "vectordb_client",
        FakeVectorDB([document("Annual leave is 25 days.", 0.9, chunk_id=1)]),
        raising=False,
    )
    monkeypatch.setattr(
        main.app,
        "template_parser",
        TemplateParser(language="en", default_language="en"),
        raising=False,
    )
    monkeypatch.setattr(nlp_routes, "ProjectModel", _ProjectModel)
    monkeypatch.setattr(
        nlp_routes,
        "DepartmentModel",
        department_model or _DepartmentModel,
    )
    monkeypatch.setattr(nlp_routes, "ConversationModel", FakeConversationModel)
    return main.app.generation_client


def _answer():
    return client.post(
        f"/api/v1/nlp/index/answer/{PROJECT_ID}",
        json={"text": "What is the annual leave policy?", "department_id": DEPT_ID},
    )


def _answer_with(payload):
    return client.post(f"/api/v1/nlp/index/answer/{PROJECT_ID}", json=payload)


def test_first_request_without_id_creates_conversation_and_persists_turn(monkeypatch):
    _install(
        monkeypatch,
        generation_result=GenerationResult(
            text='{"answer":"Annual leave is 25 days.","citation_chunk_ids":[1],"refusal":false}',
            finish_reason="STOP",
            truncated=False,
        ),
    )

    response = _answer()

    assert response.status_code == 200
    body = response.json()
    assert body["signal"] == "rag_answer_success"
    assert body["conversation_id"]
    assert len(FakeConversationModel.created) == 0  # created atomically with turn
    assert len(FakeConversationModel.created_with_turn) == 1
    saved = FakeConversationModel.created_with_turn[0]
    assert saved["project_id"] == PROJECT_ID
    assert saved["department_id"] == DEPT_ID
    assert saved["user_text"] == "What is the annual leave policy?"
    assert saved["assistant_text"] == "Annual leave is 25 days."
    assert FakeConversationModel.appended == []
    assert body["conversation_id"] == str(saved["conversation_id"])


def test_continuing_conversation_appends_turn_without_duplication(monkeypatch):
    _install(
        monkeypatch,
        generation_result=GenerationResult(
            text='{"answer":"It increases after five years.","citation_chunk_ids":[1],"refusal":false}',
            finish_reason="STOP",
            truncated=False,
        ),
    )
    existing = SimpleNamespace(
        conversation_id=CONVERSATION_ID,
        project_id=PROJECT_ID,
        department_id=DEPT_ID,
    )
    FakeConversationModel.conversations[CONVERSATION_ID] = existing
    FakeConversationModel.history[CONVERSATION_ID] = [
        {"role": "user", "content": "What is annual leave?"},
        {"role": "assistant", "content": "25 days."},
    ]

    response = _answer_with(
        {
            "text": "Does it increase after five years?",
            "department_id": DEPT_ID,
            "conversation_id": str(CONVERSATION_ID),
        }
    )

    assert response.status_code == 200
    body = response.json()
    assert body["conversation_id"] == str(CONVERSATION_ID)
    assert FakeConversationModel.created == []
    assert FakeConversationModel.created_with_turn == []
    assert len(FakeConversationModel.appended) == 1
    turn = FakeConversationModel.appended[0]
    assert turn["conversation_id"] == CONVERSATION_ID
    assert turn["user_text"] == "Does it increase after five years?"
    assert turn["assistant_text"] == "It increases after five years."
    # previous messages remain + new turn appended
    assert FakeConversationModel.history[CONVERSATION_ID][0]["content"] == "What is annual leave?"
    assert FakeConversationModel.history[CONVERSATION_ID][-1]["role"] == "assistant"


def test_unknown_conversation_id_returns_404(monkeypatch):
    _install(
        monkeypatch,
        generation_result=GenerationResult(
            text='{"answer":"ok","citation_chunk_ids":[1],"refusal":false}', finish_reason="STOP", truncated=False
        ),
    )

    response = _answer_with(
        {
            "text": "Question?",
            "department_id": DEPT_ID,
            "conversation_id": str(CONVERSATION_ID),
        }
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Conversation not found for this project."
    assert FakeConversationModel.appended == []
    assert FakeConversationModel.created_with_turn == []


def test_other_project_conversation_returns_404_without_leaking(monkeypatch):
    _install(
        monkeypatch,
        generation_result=GenerationResult(
            text='{"answer":"ok","citation_chunk_ids":[1],"refusal":false}', finish_reason="STOP", truncated=False
        ),
    )
    FakeConversationModel.conversations[OTHER_PROJECT_CONVERSATION_ID] = SimpleNamespace(
        conversation_id=OTHER_PROJECT_CONVERSATION_ID,
        project_id=OTHER_PROJECT_ID,
        department_id=DEPT_ID,
    )

    response = _answer_with(
        {
            "text": "Question?",
            "department_id": DEPT_ID,
            "conversation_id": str(OTHER_PROJECT_CONVERSATION_ID),
        }
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Conversation not found for this project."
    assert FakeConversationModel.appended == []


def test_department_mismatch_returns_409(monkeypatch):
    _install(
        monkeypatch,
        generation_result=GenerationResult(
            text='{"answer":"ok","citation_chunk_ids":[1],"refusal":false}', finish_reason="STOP", truncated=False
        ),
    )
    FakeConversationModel.conversations[CONVERSATION_ID] = SimpleNamespace(
        conversation_id=CONVERSATION_ID,
        project_id=PROJECT_ID,
        department_id=OTHER_DEPT_ID,
    )

    response = _answer_with(
        {
            "text": "Question?",
            "department_id": DEPT_ID,
            "conversation_id": str(CONVERSATION_ID),
        }
    )

    assert response.status_code == 409
    assert "cannot change department" in response.json()["detail"].lower()
    assert FakeConversationModel.appended == []


def test_upstream_failure_returns_502_and_does_not_create_or_append(monkeypatch):
    _install(monkeypatch, generation_result=None)  # provider failure -> upstream_error

    response = _answer()

    assert response.status_code == 502
    body = response.json()
    assert body["signal"] == "rag_answer_error"
    assert body["upstream_error"] == "generation_failed"
    assert body["low_confidence"] is None
    assert body["citations"] == []
    assert body["conversation_id"] is None
    assert FakeConversationModel.created == []
    assert FakeConversationModel.created_with_turn == []
    assert FakeConversationModel.appended == []


def test_upstream_failure_on_existing_conversation_does_not_append(monkeypatch):
    _install(monkeypatch, generation_result=None)
    FakeConversationModel.conversations[CONVERSATION_ID] = SimpleNamespace(
        conversation_id=CONVERSATION_ID,
        project_id=PROJECT_ID,
        department_id=DEPT_ID,
    )
    FakeConversationModel.history[CONVERSATION_ID] = [
        {"role": "user", "content": "Q1"},
        {"role": "assistant", "content": "A1"},
    ]

    response = _answer_with(
        {
            "text": "Q2",
            "department_id": DEPT_ID,
            "conversation_id": str(CONVERSATION_ID),
        }
    )

    assert response.status_code == 502
    body = response.json()
    assert body["conversation_id"] == str(CONVERSATION_ID)
    assert FakeConversationModel.appended == []
    assert FakeConversationModel.created_with_turn == []
    assert len(FakeConversationModel.history[CONVERSATION_ID]) == 2


def test_refusal_is_saved_as_completed_turn(monkeypatch):
    # no docs => controller returns refusal (completed, low_confidence=True), not upstream error
    FakeConversationModel.reset()
    monkeypatch.setattr(get_settings(), "API_KEY", "")
    monkeypatch.setattr(main.app, "db_client", object(), raising=False)
    monkeypatch.setattr(main.app, "generation_client", _Generation(None), raising=False)
    monkeypatch.setattr(main.app, "embedding_client", FakeEmbedding(), raising=False)
    monkeypatch.setattr(main.app, "vectordb_client", FakeVectorDB([]), raising=False)
    monkeypatch.setattr(
        main.app,
        "template_parser",
        TemplateParser(language="en", default_language="en"),
        raising=False,
    )
    monkeypatch.setattr(nlp_routes, "ProjectModel", _ProjectModel)
    monkeypatch.setattr(nlp_routes, "DepartmentModel", _DepartmentModel)
    monkeypatch.setattr(nlp_routes, "ConversationModel", FakeConversationModel)

    response = _answer()

    assert response.status_code == 200
    body = response.json()
    assert body["signal"] == "rag_answer_refused"
    assert body["low_confidence"] is True
    assert body["upstream_error"] is None
    assert body["citations"] == []
    assert body["answer"]
    assert body["conversation_id"]
    assert len(FakeConversationModel.created_with_turn) == 1
    saved = FakeConversationModel.created_with_turn[0]
    assert saved["user_text"] == "What is the annual leave policy?"
    assert saved["assistant_text"] == body["answer"]
    assert FakeConversationModel.appended == []


def test_invalid_department_is_rejected_before_conversation_lookup(monkeypatch):
    class _RejectDept(_DepartmentModel):
        async def is_department_assignable(self, department_id):
            return False

    _install(
        monkeypatch,
        generation_result=GenerationResult(
            text='{"answer":"ok","citation_chunk_ids":[1],"refusal":false}', finish_reason="STOP", truncated=False
        ),
        department_model=_RejectDept,
    )
    FakeConversationModel.conversations[CONVERSATION_ID] = SimpleNamespace(
        conversation_id=CONVERSATION_ID, project_id=PROJECT_ID, department_id=DEPT_ID
    )

    response = _answer_with(
        {"text": "Question?", "department_id": 999, "conversation_id": str(CONVERSATION_ID)}
    )

    assert response.status_code == 422
    assert FakeConversationModel.appended == []
    assert FakeConversationModel.created_with_turn == []
