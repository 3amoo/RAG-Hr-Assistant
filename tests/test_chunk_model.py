import pytest

from models.ChunkModel import ChunkModel


class _Session:
    def __init__(self):
        self.batches = []
        self.flushes = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def begin(self):
        return self

    def add_all(self, chunks):
        self.batches.append(list(chunks))

    async def flush(self):
        self.flushes += 1


class _DbClient:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


@pytest.mark.asyncio
async def test_insert_many_chunks_flushes_each_batch():
    session = _Session()
    chunks = list(range(250))

    count = await ChunkModel(_DbClient(session)).insert_many_chunks(
        chunks, batch_size=100
    )

    assert count == 250
    assert [len(batch) for batch in session.batches] == [100, 100, 50]
    assert session.flushes == 3


@pytest.mark.asyncio
async def test_insert_many_chunks_rejects_zero_batch_size():
    session = _Session()

    with pytest.raises(ValueError, match="batch_size must be at least 1"):
        await ChunkModel(_DbClient(session)).insert_many_chunks(
            [object()], batch_size=0
        )