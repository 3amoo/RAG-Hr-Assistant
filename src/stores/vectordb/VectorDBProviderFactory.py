# ======================================================
# Import Libs
# ======================================================

from .providers import QdrantDBProvider, PGVectorProvider
from .VectorDBEnums import VectorDBEnums
from controllers.BaseController import BaseController
from sqlalchemy.orm import sessionmaker


# ======================================================
# Func.
# ======================================================
# - VectorDBProviderFactory — instantiate the configured vector store
#   - __init__ — initialize instance state and dependencies
#   - create — build a provider instance from settings
# ======================================================

class VectorDBProviderFactory:
    def __init__(self, config, db_client: sessionmaker=None):
        self.config = config
        self.base_controller = BaseController()
        self.db_client = db_client

    def create(self, provider: str):
        if provider == VectorDBEnums.QDRANT.value:
            qdrant_db_client = None
            if not self.config.QDRANT_URL:
                qdrant_db_client = self.base_controller.get_database_path(
                    db_name=self.config.VECTOR_DB_PATH
                )

            return QdrantDBProvider(
                db_client=qdrant_db_client,
                distance_method=self.config.VECTOR_DB_DISTANCE_METHOD,
                default_vector_size=self.config.EMBEDDING_MODEL_SIZE,
                index_threshold=self.config.VECTOR_DB_PGVEC_INDEX_THRESHOLD,
                url=self.config.QDRANT_URL,
                api_key=self.config.QDRANT_API_KEY,
            )
        
        if provider == VectorDBEnums.PGVECTOR.value:
            return PGVectorProvider(
                db_client=self.db_client,
                distance_method=self.config.VECTOR_DB_DISTANCE_METHOD,
                default_vector_size=self.config.EMBEDDING_MODEL_SIZE,
                index_threshold=self.config.VECTOR_DB_PGVEC_INDEX_THRESHOLD,
            )
        
        raise ValueError(
            f"Unsupported vector DB backend {provider!r}; "
            f"supported: {[item.value for item in VectorDBEnums]}"
        )
