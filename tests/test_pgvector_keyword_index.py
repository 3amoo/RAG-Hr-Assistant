import pytest

from stores.vectordb.providers.PGVectorProvider import PGVectorProvider


class _Result:
    def __init__(self, scalar=None):
        self._scalar = scalar

    def scalar_one_or_none(self):
        return self._scalar

    def fetchall(self):
        return []


class _Session:
    def __init__(self, results):
        self.results = list(results)
        self.executed = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def begin(self):
        return self

    async def execute(self, sql, params=None):
        self.executed.append((str(sql), params or {}))
        return self.results.pop(0) if self.results else _Result()


class _DbClient:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


def _provider(session):
    return PGVectorProvider(
        db_client=_DbClient(session),
        distance_method="cosine",
    )


@pytest.mark.asyncio
async def test_create_collection_adds_keyword_column_and_gin_index(monkeypatch):
    # advisory lock, table-exists check, create table, unique index,
    # generation index, keyword index
    session = _Session([
        _Result(),
        _Result(scalar=None),
        _Result(),
        _Result(),
        _Result(),
        _Result(),
    ])
    provider = _provider(session)

    async def _ensure(**kwargs):
        return True

    monkeypatch.setattr(provider, "ensure_keyword_index", _ensure)

    await provider.create_collection(
        collection_name="vectors_1024_1",
        embedding_size=1024,
    )

    sqls = "\n".join(sql for sql, _ in session.executed)
    assert "text_search tsvector" in sqls
    assert "GENERATED ALWAYS AS (to_tsvector('simple'" in sqls
    assert "USING GIN (text_search)" in sqls


@pytest.mark.asyncio
async def test_ensure_keyword_index_adds_missing_column(monkeypatch):
    # advisory lock, column check (missing), ALTER, create index
    session = _Session([
        _Result(),
        _Result(scalar=None),
        _Result(),
        _Result(),
    ])
    provider = _provider(session)

    async def _exists(**kwargs):
        return True

    monkeypatch.setattr(provider, "is_collection_existed", _exists)

    assert await provider.ensure_keyword_index("vectors_1024_1") is True

    sqls = "\n".join(sql for sql, _ in session.executed)
    assert "ALTER TABLE" in sqls
    assert "ADD COLUMN text_search tsvector" in sqls
    assert "USING GIN (text_search)" in sqls


@pytest.mark.asyncio
async def test_ensure_keyword_index_is_idempotent(monkeypatch):
    # advisory lock, column check (present), create index if not exists
    session = _Session([
        _Result(),
        _Result(scalar=1),
        _Result(),
    ])
    provider = _provider(session)

    async def _exists(**kwargs):
        return True

    monkeypatch.setattr(provider, "is_collection_existed", _exists)

    assert await provider.ensure_keyword_index("vectors_1024_1") is True

    sqls = "\n".join(sql for sql, _ in session.executed)
    assert "ALTER TABLE" not in sqls
    assert "USING GIN (text_search)" in sqls
