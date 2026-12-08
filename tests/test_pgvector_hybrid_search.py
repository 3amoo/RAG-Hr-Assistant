from types import SimpleNamespace

import pytest

from stores.vectordb.providers.PGVectorProvider import PGVectorProvider


class _Result:
    def __init__(self, rows=None):
        self.rows = rows or []

    def fetchall(self):
        return self.rows


class _Session:
    def __init__(self, rows=None):
        self.rows = rows
        self.executed = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def begin(self):
        return self

    async def execute(self, sql, params=None):
        self.executed.append((str(sql), params or {}))
        return _Result(self.rows)


class _DbClient:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


def test_provider_rejects_non_positive_hybrid_parameters():
    session = _Session()
    with pytest.raises(ValueError):
        _provider(session, hybrid_candidate_limit=0)
    with pytest.raises(ValueError):
        _provider(session, rrf_k=0)


def _provider(session, **kwargs):
    provider = PGVectorProvider(
        db_client=_DbClient(session),
        distance_method="cosine",
        **kwargs,
    )

    async def collection_exists(*, collection_name):
        return True

    provider.is_collection_existed = collection_exists
    provider.hnsw_ef_search = None
    return provider


@pytest.mark.asyncio
async def test_hybrid_search_merges_vector_and_keyword_ranks():
    session = _Session()
    provider = _provider(
        session,
        hybrid_search_enabled=True,
        hybrid_candidate_limit=25,
        rrf_k=60,
    )

    results = await provider.search_by_vector(
        collection_name="vectors_1024_1",
        vector=[0.1, 0.2],
        limit=5,
        generation_id="generation-id",
        project_id=1,
        department_id=2,
        query_text="HR-17 harassment",
    )

    assert results == []
    sql, params = session.executed[0]
    assert "WITH filtered AS" in sql
    assert "vector_candidates AS" in sql
    assert "keyword_candidates AS" in sql
    assert "websearch_to_tsquery('simple', :query_text)" in sql
    assert "fused.rrf_score" in sql
    assert "kc.keyword_score AS keyword_score" in sql
    assert "f.doc_metadata AS doc_metadata" in sql
    assert "JOIN filtered AS f ON f.id = fused.id" in sql
    assert "ORDER BY fused.rrf_score DESC, f.id ASC" in sql
    assert params["query_text"] == "17 OR harassment OR hr"
    assert params["candidate_limit"] == 25
    assert params["rrf_k"] == 60
    assert params["limit"] == 5


@pytest.mark.asyncio
async def test_hybrid_search_keeps_vector_score_and_returns_rrf_debug_metadata():
    row = SimpleNamespace(
        text="Harassment reporting",
        score=0.8,
        chunk_id=7,
        doc_metadata='{"section": "HR-17", "language": "en"}',
        chunk_hash="hash-7",
        rrf_score=0.03,
        vector_rank=2,
        keyword_rank=1,
        keyword_score=0.6,
    )
    session = _Session(rows=[row])
    provider = _provider(session, hybrid_search_enabled=True)

    results = await provider.search_by_vector(
        collection_name="vectors_1024_1",
        vector=[0.1, 0.2],
        limit=5,
        generation_id="generation-id",
        project_id=1,
        department_id=2,
        query_text="HR-17 harassment",
    )

    assert len(results) == 1
    document = results[0]
    assert document.score == 0.8
    assert document.metadata["section"] == "HR-17"
    assert document.metadata["chunk_hash"] == "hash-7"
    assert document.metadata["rrf_score"] == 0.03
    assert document.metadata["vector_rank"] == 2
    assert document.metadata["keyword_rank"] == 1
    assert document.metadata["keyword_score"] == 0.6


@pytest.mark.asyncio
async def test_hybrid_search_applies_metadata_filters_to_shared_branch():
    session = _Session()
    provider = _provider(session, hybrid_search_enabled=True)

    await provider.search_by_vector(
        collection_name="vectors_1024_1",
        vector=[0.1, 0.2],
        limit=5,
        generation_id="generation-id",
        project_id=1,
        department_id=2,
        query_text="HR-17",
        language="ar",
        doc_type="policy",
        as_of="2026-12-01",
    )

    sql, params = session.executed[0]
    assert "metadata->>'language' = :language" in sql
    assert "metadata->>'doc_type' = :doc_type" in sql
    assert "metadata->>'effective_date' <= :as_of" in sql
    assert params["language"] == "ar"
    assert params["doc_type"] == "policy"
    assert params["as_of"] == "2026-12-01"
    # The shared CTE is the only place the row filters may appear.
    assert sql.count("a.department_id = :department_id") == 1


@pytest.mark.asyncio
async def test_vector_search_applies_metadata_filters_without_hybrid():
    session = _Session()
    provider = _provider(session, hybrid_search_enabled=False)

    await provider.search_by_vector(
        collection_name="vectors_1024_1",
        vector=[0.1, 0.2],
        limit=5,
        generation_id="generation-id",
        project_id=1,
        department_id=2,
        query_text="ignored",
        language="en",
        doc_type="policy",
        as_of="2026-12-01",
    )

    sql, params = session.executed[0]
    assert "vector_candidates" not in sql
    assert "metadata->>'language' = :language" in sql
    assert params["language"] == "en"
    assert params["as_of"] == "2026-12-01"
    assert "query_text" not in params
