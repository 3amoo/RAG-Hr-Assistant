import pytest

from stores.vectordb.providers.PGVectorProvider import PGVectorProvider


class _Result:
    def fetchall(self):
        return []


class _Session:
    def __init__(self):
        self.executed = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def begin(self):
        return self

    async def execute(self, sql, params=None):
        self.executed.append((str(sql), params or {}))
        return _Result()


class _DbClient:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


@pytest.mark.asyncio
async def test_search_uses_database_active_generation_not_stale_argument(monkeypatch):
    session = _Session()
    provider = PGVectorProvider(
        db_client=_DbClient(session),
        distance_method="cosine",
    )

    async def collection_exists(*, collection_name):
        return True

    monkeypatch.setattr(
        provider,
        "is_collection_existed",
        collection_exists,
    )

    # Prevent an optional HNSW setting query in this focused test.
    provider.hnsw_ef_search = None

    results = await provider.search_by_vector(
        collection_name="vectors_1024_1",
        vector=[0.1, 0.2],
        limit=5,
        generation_id="stale-generation-id",
        project_id=1,
        department_id=2,
    )

    assert results == []
    assert len(session.executed) == 1

    sql, params = session.executed[0]

    # The active generation must come from the projects row in this query.
    assert "JOIN projects AS p" in sql
    assert "= p.active_generation_id" in sql

    # The stale generation argument must not control the SQL filter.
    assert " = :generation_id" not in sql
    assert "generation_id" not in params

    assert params["project_id"] == 1
    assert params["department_id"] == 2
    assert params["limit"] == 5


@pytest.mark.parametrize(
    ("limit", "expected_value"),
    [
        (10, "64"),
        (90, "90"),
    ],
)
@pytest.mark.asyncio
async def test_search_applies_configured_hnsw_ef_search(
    monkeypatch, limit, expected_value
):
    session = _Session()
    provider = PGVectorProvider(
        db_client=_DbClient(session),
        distance_method="cosine",
        hnsw_ef_search=64,
    )

    async def collection_exists(*, collection_name):
        return True

    monkeypatch.setattr(
        provider,
        "is_collection_existed",
        collection_exists,
    )

    results = await provider.search_by_vector(
        collection_name="vectors_1024_1",
        vector=[0.1, 0.2],
        limit=limit,
        generation_id="generation-id",
        project_id=1,
        department_id=2,
    )

    assert results == []
    assert len(session.executed) == 2

    config_sql, config_params = session.executed[0]

    assert "set_config('hnsw.ef_search'" in config_sql
    assert config_params == {"value": expected_value}

    search_sql, search_params = session.executed[1]

    assert "JOIN projects AS p" in search_sql
    assert search_params["project_id"] == 1
    assert search_params["department_id"] == 2