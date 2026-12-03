import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from amqp.exceptions import (
    AccessRefused,
    ChannelError,
    ConnectionError as AmqpConnectionError,
)
from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import (
    ConnectionError as RedisConnectionError,
    ResponseError as RedisResponseError,
    TimeoutError as RedisTimeoutError,
)

from routes import data as data_routes
from routes import nlp as nlp_routes
from routes.schemes.data import ProcessRequest
from routes.schemes.nlp import PushRequest


request_obj = SimpleNamespace(app=SimpleNamespace(db_client=object()))
process_request = ProcessRequest(file_id="file.txt")
push_request = PushRequest()

BROKER_ERROR_TYPES = [
    pytest.param(KombuOperationalError, id="kombu_operational"),
    pytest.param(AccessRefused, id="amqp_access_refused"),
    pytest.param(AmqpConnectionError, id="amqp_connection"),
    pytest.param(ChannelError, id="amqp_channel"),
    pytest.param(RedisConnectionError, id="redis_connection"),
    pytest.param(RedisTimeoutError, id="redis_timeout"),
]


class FakeProjectModel:
    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def get_project_or_create_one(self, project_id):
        return SimpleNamespace(project_id=project_id)


class FakeGenerationModel:
    def __init__(self):
        self.status_calls = []

    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def set_status(self, generation_id, status, **kwargs):
        self.status_calls.append((generation_id, status, kwargs))


class FakeRunModel:
    def __init__(self):
        self.fail_calls = []

    @classmethod
    async def create_instance(cls, db_client):
        return cls()

    async def create_run_with_new_generation(self, **kwargs):
        run = SimpleNamespace(run_id=uuid4())
        generation = SimpleNamespace(generation_id=uuid4())
        return run, generation, True, False

    async def fail_run(self, run_id, error=None, result=None):
        self.fail_calls.append((run_id, error, result))


@pytest.fixture
def models(monkeypatch):
    generation_model = FakeGenerationModel()
    run_model = FakeRunModel()

    class _GenerationModel(FakeGenerationModel):
        @classmethod
        async def create_instance(cls, db_client):
            return generation_model

    class _RunModel(FakeRunModel):
        @classmethod
        async def create_instance(cls, db_client):
            return run_model

    for module in (data_routes, nlp_routes):
        monkeypatch.setattr(module, "ProjectModel", FakeProjectModel)
        monkeypatch.setattr(module, "ProjectIndexGenerationModel", _GenerationModel)
        monkeypatch.setattr(module, "ProjectIndexRunModel", _RunModel)

    return generation_model, run_model


def _raise(error_type):
    def _raiser(*args, **kwargs):
        raise error_type("broker unavailable")
    return _raiser


def _assert_broker_unavailable(response):
    assert response.status_code == 503
    assert "Task queue unavailable" in json.loads(response.body)["detail"]


def _assert_failed_run_marked(generation_model, run_model):
    assert len(run_model.fail_calls) == 1
    assert run_model.fail_calls[0][2] == {"signal": "broker_unavailable"}
    assert len(generation_model.status_calls) == 1
    assert generation_model.status_calls[0][1] == "FAILED"


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", BROKER_ERROR_TYPES)
async def test_process_returns_503_for_broker_errors(monkeypatch, error_type):
    monkeypatch.setattr(data_routes.process_project_files, "delay", _raise(error_type))

    response = await data_routes.process_endpoint(request_obj, 1, process_request)

    _assert_broker_unavailable(response)


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", BROKER_ERROR_TYPES)
async def test_process_and_push_returns_503_and_marks_failed(
    monkeypatch, models, error_type
):
    generation_model, run_model = models
    monkeypatch.setattr(
        data_routes.process_and_push_workflow, "delay", _raise(error_type)
    )

    response = await data_routes.process_and_push_endpoint(
        request_obj, 1, process_request
    )

    _assert_broker_unavailable(response)
    _assert_failed_run_marked(generation_model, run_model)


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", BROKER_ERROR_TYPES)
async def test_nlp_index_returns_503_and_marks_failed(monkeypatch, models, error_type):
    generation_model, run_model = models
    monkeypatch.setattr(nlp_routes.index_data_content, "delay", _raise(error_type))

    response = await nlp_routes.index_project(request_obj, 1, push_request)

    _assert_broker_unavailable(response)
    _assert_failed_run_marked(generation_model, run_model)


@pytest.mark.asyncio
async def test_process_does_not_mask_non_broker_errors(monkeypatch):
    monkeypatch.setattr(
        data_routes.process_project_files, "delay", _raise(RedisResponseError)
    )

    with pytest.raises(RedisResponseError):
        await data_routes.process_endpoint(request_obj, 1, process_request)