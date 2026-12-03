import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from types import SimpleNamespace

import main
import routes.data as data_routes
from helpers.auth import verify_api_key
from helpers.config import get_settings


# No `with` block: startup would try to connect to Postgres/LLM providers.
client = TestClient(main.app)

PROTECTED_PATH = "/api/v1/data/process/1"
BODY = {"file_id": "test.txt"}


def _set_key(monkeypatch, value):
    monkeypatch.setattr(get_settings(), "API_KEY", value)


def _accept_tasks(monkeypatch):
    monkeypatch.setattr(
        data_routes.process_project_files,
        "delay",
        lambda *args, **kwargs: SimpleNamespace(id="test-task"),
    )


def test_missing_key_is_rejected(monkeypatch):
    _set_key(monkeypatch, "secret")

    response = client.post(PROTECTED_PATH, json=BODY)

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing API key"


def test_wrong_key_is_rejected(monkeypatch):
    _set_key(monkeypatch, "secret")

    response = client.post(
        PROTECTED_PATH, json=BODY, headers={"X-API-Key": "wrong"}
    )

    assert response.status_code == 401


def test_correct_key_passes_auth(monkeypatch):
    _set_key(monkeypatch, "secret")
    _accept_tasks(monkeypatch)

    response = client.post(
        PROTECTED_PATH, json=BODY, headers={"X-API-Key": "secret"}
    )

    assert response.status_code == 200
    assert response.json()["task_id"] == "test-task"


def test_open_local_access_when_no_api_key_configured(monkeypatch):
    _set_key(monkeypatch, "")
    _accept_tasks(monkeypatch)

    response = client.post(PROTECTED_PATH, json=BODY)

    assert response.status_code != 401
    assert response.json()["task_id"] == "test-task"

@pytest.mark.asyncio
async def test_non_ascii_key_is_rejected_not_500(monkeypatch):
    _set_key(monkeypatch, "secret")

    with pytest.raises(HTTPException) as exc:
        await verify_api_key(api_key="sécret", settings=get_settings())

    assert exc.value.status_code == 401