import asyncio
import importlib
import threading
from types import SimpleNamespace

from stores.vectordb.providers import QdrantDBProvider

qdrant_provider_module = importlib.import_module(
    "stores.vectordb.providers.QdrantDBProvider"
)


class ThreadRecordingClient:
    """Minimal synchronous Qdrant client that records the thread of each call."""

    def __init__(self, **kwargs):
        self.threads = []
        self.collections = object()

    def _record(self):
        self.threads.append(threading.current_thread().name)

    def collection_exists(self, collection_name):
        self._record()
        return True

    def get_collections(self):
        self._record()
        return SimpleNamespace(collections=self.collections)

    def get_collection(self, collection_name):
        self._record()
        return {"status": "ok"}

    def delete_collection(self, collection_name):
        self._record()
        return True

    def create_collection(self, **kwargs):
        self._record()
        return True

    def upsert(self, **kwargs):
        self._record()
        return True

    def query_points(self, **kwargs):
        self._record()
        return SimpleNamespace(points=[])

    def delete(self, **kwargs):
        self._record()
        return True

    def close(self):
        self._record()


async def _exercise_read_and_write_paths(provider):
    name = "vectors_1024_1"
    await provider.is_collection_existed(name)
    await provider.list_all_collections()
    await provider.get_collection_info(name)
    await provider.delete_collection(name)
    await provider.create_collection(name, embedding_size=1024)
    await provider.insert_one(name, "text", [0.1] * 1024, record_id=1)
    await provider.insert_many(name, ["text"], [[0.1] * 1024], record_ids=[1])
    await provider.search_by_vector(name, [0.1] * 1024)
    await provider.delete_generation_vectors(name, "generation-1")


def test_qdrant_reads_and_writes_run_off_the_event_loop_thread():
    fake = ThreadRecordingClient()
    provider = QdrantDBProvider(db_client="unused")
    provider.client = fake

    asyncio.run(_exercise_read_and_write_paths(provider))

    assert len(fake.threads) == 15
    assert all(name != threading.current_thread().name for name in fake.threads)


def test_qdrant_connect_and_disconnect_run_off_the_event_loop_thread(monkeypatch):
    fake = ThreadRecordingClient()

    def client_factory(**kwargs):
        fake._record()
        return fake

    monkeypatch.setattr(qdrant_provider_module, "QdrantClient", client_factory)

    provider = QdrantDBProvider(db_client="unused")

    async def connect_then_disconnect():
        await provider.connect()
        await provider.disconnect()

    asyncio.run(connect_then_disconnect())

    assert len(fake.threads) == 2
    assert all(name != threading.current_thread().name for name in fake.threads)
    assert provider.client is None
