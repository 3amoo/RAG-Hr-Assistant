import pytest

from controllers import NLPController
from stores.vectordb.VectorDBEnums import PgVectorTableSchemeEnums
from stores.vectordb.providers.PGVectorProvider import PGVectorProvider


@pytest.mark.parametrize("embedding_size", [768, 1024])
def test_collection_name_uses_configured_embedding_size(embedding_size):
    provider = PGVectorProvider(
        db_client=None,
        distance_method="cosine",
        default_vector_size=embedding_size,
        index_threshold=100,
    )

    controller = NLPController(
        provider,
        None,
        None,
        None,
    )

    assert controller.create_collection_name(7) == (
        f"vectors_{embedding_size}_7"
    )


def test_pgvector_table_prefix_matches_collection_prefix():
    assert PgVectorTableSchemeEnums._PREFIX.value == "vectors_"