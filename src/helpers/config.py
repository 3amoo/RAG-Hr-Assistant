# ======================================================
# Import Libs
# ======================================================

from functools import lru_cache
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# ======================================================
# Func.
# ======================================================
# - Settings — typed application configuration from env
# - get_settings — return the cached Settings instance
# ======================================================

class Settings(BaseSettings):

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str
    APP_VERSION: str

    # Single shared key for the local API. Empty disables auth for local dev.
    API_KEY: str = ""
    METRICS_PATH: str = "/metrics"

    FILE_ALLOWED_TYPES: list
    FILE_MAX_SIZE: int

    FILE_UPLOAD_READ_BYTES: int = Field(
        validation_alias=AliasChoices(
            "FILE_UPLOAD_READ_BYTES",
            "FILE_DEFAULT_CHUNK_SIZE",
        )
    )

    POSTGRES_USERNAME: str
    POSTGRES_PASSWORD: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int
    POSTGRES_MAIN_DATABASE: str

    GENERATION_BACKEND: str
    EMBEDDING_BACKEND: str

    OPENAI_API_KEY: str = ""
    OPENAI_API_URL: str = ""
    COHERE_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    NVIDIA_API_KEY: str = ""
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"


    GENERATION_MODEL_ID: str = ""
    EMBEDDING_MODEL_ID: str = ""
    EMBEDDING_MODEL_SIZE: int = 1024
    INPUT_DAFAULT_MAX_CHARACTERS: int = 1024
    GENERATION_DAFAULT_MAX_TOKENS: int = 800
    GENERATION_DAFAULT_TEMPERATURE: float = 0.1
    # Upper bound for a single upstream LLM request (generation or embedding).
    LLM_REQUEST_TIMEOUT_SECONDS: float = 30.0

    VECTOR_DB_DISTANCE_METHOD: str = "cosine"
    VECTOR_DB_PGVEC_INDEX_THRESHOLD: int = 100
    VECTOR_DB_PGVEC_HNSW_EF_SEARCH: int = Field(default=40, ge=1, le=1000)

    PRIMARY_LANG: str = "en"
    DEFAULT_LANG: str = "en"

    # Retrievals scoring.
    MIN_RETRIEVAL_SCORE: float = 0.21

    # Hybrid retrieval: merge vector and keyword ranks with reciprocal rank fusion.
    HYBRID_SEARCH_ENABLED: bool = False
    HYBRID_SEARCH_CANDIDATE_LIMIT: int = 30
    HYBRID_RRF_K: int = 60

    # Optional local reranking of the retrieved candidate set.
    RERANK_ENABLED: bool = False
    RERANK_CANDIDATE_LIMIT: int = 20

    # Celery configuration
    CELERY_BROKER_URL: str = ""
    CELERY_RESULT_BACKEND: str = ""
    CELERY_TASK_SERIALIZER: str = "json"
    CELERY_TASK_TIME_LIMIT: int = 600
    CELERY_TASK_ACKS_LATE: bool = True
    CELERY_WORKER_CONCURRENCY: int = 2
    CELERY_FLOWER_PASSWORD: str = ""
    FLOWER_AUTH_USER: str = "admin"

    # Chunking / embedding input
    CHUNK_CONTEXT_HEADER: bool = False
    ARABIC_NORMALIZE_EMBEDDINGS: bool = False


@lru_cache
def get_settings():
    return Settings()
