from types import SimpleNamespace

import pytest

from controllers import NLPController
from stores.vectordb.VectorDBEnums import PgVectorTableSchemeEnums, VectorDBEnums
from stores.vectordb.VectorDBProviderFactory import VectorDBProviderFactory


@pytest.mark.parametrize("embedding_size", [768, 1024])
def test_collection_name_uses_configured_embedding_size(embedding_size):
    config = SimpleNamespace(
        QDRANT_URL="",
        QDRANT_API_KEY="",
        VECTOR_DB_PATH="qdrant_db",
        VECTOR_DB_DISTANCE_METHOD="cosine",
        EMBEDDING_MODEL_SIZE=embedding_size,
        VECTOR_DB_PGVEC_INDEX_THRESHOLD=100,
    )
    provider = VectorDBProviderFactory(config).create(VectorDBEnums.PGVECTOR.value)

    controller = NLPController(provider, None, None, None)

    assert controller.create_collection_name(7) == f"vectors_{embedding_size}_7"


def test_pgvector_table_prefix_matches_collection_prefix():
    assert PgVectorTableSchemeEnums._PREFIX.value == "vectors_"