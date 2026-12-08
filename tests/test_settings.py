from helpers.config import Settings


def test_security_and_retrieval_defaults(monkeypatch):
    # conftest injects these to make the app testable; remove them so this
    # test checks the model's own defaults, not the test environment.
    for name in (
        "API_KEY",
        "METRICS_PATH",
        "MIN_RETRIEVAL_SCORE",
        "VECTOR_DB_PGVEC_HNSW_EF_SEARCH",
        "HYBRID_SEARCH_ENABLED",
        "HYBRID_SEARCH_CANDIDATE_LIMIT",
        "HYBRID_RRF_K",
        "RERANK_ENABLED",
        "RERANK_CANDIDATE_LIMIT",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.API_KEY == ""
    assert settings.METRICS_PATH == "/metrics"
    assert settings.MIN_RETRIEVAL_SCORE == 0.21
    assert settings.FLOWER_AUTH_USER == "admin"
    assert settings.LLM_REQUEST_TIMEOUT_SECONDS == 30.0
    assert settings.VECTOR_DB_PGVEC_HNSW_EF_SEARCH == 40
    assert settings.HYBRID_SEARCH_ENABLED is False
    assert settings.HYBRID_SEARCH_CANDIDATE_LIMIT == 30
    assert settings.HYBRID_RRF_K == 60
    assert settings.RERANK_ENABLED is False
    assert settings.RERANK_CANDIDATE_LIMIT == 20


def test_hnsw_ef_search_can_be_configured(monkeypatch):
    monkeypatch.setenv("VECTOR_DB_PGVEC_HNSW_EF_SEARCH", "80")

    settings = Settings(_env_file=None)

    assert settings.VECTOR_DB_PGVEC_HNSW_EF_SEARCH == 80