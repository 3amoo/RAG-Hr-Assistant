from types import SimpleNamespace

import pytest

import tasks.file_processing as fp


class _Task:
    def __init__(self):
        self.request = SimpleNamespace(id="task-1")
        self.states = []

    def update_state(self, state, meta=None):
        self.states.append((state, meta))


@pytest.fixture
def harness(monkeypatch):
    def _install(assets, engine_fails=False):
        state = SimpleNamespace(
            reset_collections=[], reset_chunks=[], inserted=[], status_updates=[],
            disconnects=[],
        )

        class _Engine:
            async def dispose(self):
                if engine_fails:
                    raise RuntimeError("dispose failed")

        class _VectorDB:
            async def delete_collection(self, collection_name):
                state.reset_collections.append(collection_name)

            async def disconnect(self):
                state.disconnects.append(True)

        async def _setup_utils():
            return (
                _Engine(), object(), object(), object(),
                object(), object(), _VectorDB(), object(),
            )

        monkeypatch.setattr(fp, "get_setup_utils", _setup_utils)
        monkeypatch.setattr(
            fp, "get_settings", lambda: SimpleNamespace(CELERY_TASK_TIME_LIMIT=600)
        )

        class _IdempotencyManager:
            def __init__(self, db_client, db_engine):
                pass

            async def claim_task(self, **kwargs):
                return (
                    SimpleNamespace(execution_id=1, status="PENDING", result=None),
                    True,
                )

            async def update_task_status(self, execution_id, status, result=None):
                state.status_updates.append((execution_id, status, result))

        monkeypatch.setattr(fp, "IdempotencyManager", _IdempotencyManager)

        class _ProjectModel:
            @classmethod
            async def create_instance(cls, db_client):
                return cls()

            async def get_project_or_create_one(self, project_id):
                return SimpleNamespace(project_id=project_id)

        monkeypatch.setattr(fp, "ProjectModel", _ProjectModel)

        class _NLPController:
            def __init__(self, **kwargs):
                pass

            def create_collection_name(self, project_id):
                return "vectors_1024_1"

        monkeypatch.setattr(fp, "NLPController", _NLPController)

        class _AssetModel:
            @classmethod
            async def create_instance(cls, db_client):
                return cls()

            async def get_all_project_assets(self, asset_project_id, asset_type):
                return assets

        monkeypatch.setattr(fp, "AssetModel", _AssetModel)

        class _ProcessController:
            def __init__(self, project_id):
                pass

            def get_file_content(self, file_id):
                if file_id == "bad.pdf":
                    raise ValueError("corrupt PDF")
                return object()

            def process_file_content(
                self, file_content, file_id, chunk_size, overlap_size
            ):
                return [
                    SimpleNamespace(
                        page_content="text", metadata={"source": file_id}
                    )
                ]

        monkeypatch.setattr(fp, "ProcessController", _ProcessController)

        class _ChunkModel:
            @classmethod
            async def create_instance(cls, db_client):
                return cls()

            async def delete_chunks_by_project_id(self, project_id):
                state.reset_chunks.append(project_id)
                return 1

            async def insert_many_chunks(self, chunks):
                state.inserted.append(list(chunks))
                return len(chunks)

        monkeypatch.setattr(fp, "ChunkModel", _ChunkModel)

        return state, _Task()

    return _install


@pytest.mark.asyncio
async def test_bad_file_is_skipped_and_good_file_is_processed(harness):
    state, task = harness(
        [
            SimpleNamespace(asset_id=1, asset_name="good.txt"),
            SimpleNamespace(asset_id=2, asset_name="bad.pdf"),
        ]
    )

    result = await fp._process_project_files(
        task, project_id=1, file_id=None, chunk_size=100, overlap_size=20, do_reset=1
    )

    assert result["processed_files"] == 1
    assert result["inserted_chunks"] == 1
    assert [item["file_id"] for item in result["skipped_files"]] == ["bad.pdf"]
    assert "corrupt PDF" in result["skipped_files"][0]["reason"]
    assert state.reset_collections == ["vectors_1024_1"]
    assert state.reset_chunks == [1]
    assert len(state.inserted[0]) == 1


@pytest.mark.asyncio
async def test_all_bad_files_do_not_reset_existing_data(harness):
    state, task = harness([SimpleNamespace(asset_id=2, asset_name="bad.pdf")])

    result = await fp._process_project_files(
        task, project_id=1, file_id=None, chunk_size=100, overlap_size=20, do_reset=1
    )

    assert result["processed_files"] == 0
    assert result["inserted_chunks"] == 0
    assert len(result["skipped_files"]) == 1
    assert state.reset_collections == []
    assert state.reset_chunks == []
    assert state.inserted == [[]]




@pytest.mark.asyncio
async def test_vector_disconnect_runs_even_if_engine_dispose_fails(harness):
    state, task = harness(
        [SimpleNamespace(asset_id=1, asset_name="good.txt")],
        engine_fails=True,
    )

    await fp._process_project_files(
        task, project_id=1, file_id=None, chunk_size=100, overlap_size=20, do_reset=0
    )

    assert state.disconnects == [True]