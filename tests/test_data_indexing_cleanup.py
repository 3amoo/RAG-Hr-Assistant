import importlib
import uuid
from types import SimpleNamespace

import pytest

import tasks.data_indexing as di

generation_module = importlib.import_module("models.ProjectIndexGenerationModel")
run_module = importlib.import_module("models.ProjectIndexRunModel")

class _Task:
    def __init__(self):
        self.request = SimpleNamespace(id="task-1")
        self.states = []

    def update_state(self, state, meta=None):
        self.states.append((state, meta))


@pytest.mark.asyncio
async def test_progress_bar_closed_when_paging_loop_raises(monkeypatch):
    state = SimpleNamespace(closed=0, disconnects=0, disposed=0)

    class _Engine:
        async def dispose(self):
            state.disposed += 1

    class _VectorDB:
        async def create_collection(self, **kwargs):
            return None

        async def disconnect(self):
            state.disconnects += 1

    async def _setup_utils():
        return (
            _Engine(),
            object(),  # db_client
            object(),  # generation_client
            SimpleNamespace(embedding_size=1024),  # embedding_client
            _VectorDB(),
            object(),  # template_parser
        )

    monkeypatch.setattr(di, "get_setup_utils", _setup_utils)

    class _RunModel:
        @classmethod
        async def create_instance(cls, db_client):
            return cls()

        async def get_run(self, run_id):
            return SimpleNamespace(
                run_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
                generation_id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
                status="PENDING",
            )

        async def claim_run(self, run_id, celery_task_id=None):
            return True

        async def fail_run(self, run_id, error=None, result=None):
            return None

        async def heartbeat(self, run_id):
            return None

    class _GenerationModel:
        @classmethod
        async def create_instance(cls, db_client):
            return cls()

        async def set_status(self, generation_id, status, **kwargs):
            return None

    # These are imported inside _index_data_content at call time.
    monkeypatch.setattr(run_module, "ProjectIndexRunModel", _RunModel)
    monkeypatch.setattr(
        generation_module, "ProjectIndexGenerationModel", _GenerationModel
    )

    class _ProjectModel:
        @classmethod
        async def create_instance(cls, db_client):
            return cls()

        async def get_project_or_create_one(self, project_id):
            return SimpleNamespace(project_id=project_id)

    monkeypatch.setattr(di, "ProjectModel", _ProjectModel)

    class _ChunkModel:
        @classmethod
        async def create_instance(cls, db_client):
            return cls()

        async def get_total_chunks_count(
            self, project_id, max_chunk_id=None, index_batch_id=None
        ):
            return 1

        async def get_project_chunks(self, **kwargs):
            raise RuntimeError("paging failed")
        async def get_max_chunk_id(self, project_id, index_batch_id=None):
            return 1

    monkeypatch.setattr(di, "ChunkModel", _ChunkModel)

    class _NLPController:
        def __init__(self, **kwargs):
            pass

        def create_collection_name(self, project_id):
            return "vectors_1024_1"

    monkeypatch.setattr(di, "NLPController", _NLPController)

    class _ProgressBar:
        def __init__(self, **kwargs):
            pass

        def update(self, count):
            pass

        def close(self):
            state.closed += 1

    monkeypatch.setattr(di, "tqdm", _ProgressBar)

    with pytest.raises(RuntimeError, match="paging failed"):
        await di._index_data_content(
            _Task(), 1, 0, run_id="run-1", generation_id="gen-1"
        )

    assert state.closed == 1
    assert state.disposed == 1
    assert state.disconnects == 1