APP_NAME="RAG-Hr-Assistant"
APP_VERSION="0.1"

# ========================= Security Config =========================
# Shared API key for local use. Leave empty only for trusted local development.
API_KEY="CHANGE_ME"
METRICS_PATH="/metrics"

FILE_ALLOWED_TYPES=["text/plain", "application/pdf"]
FILE_MAX_SIZE=10
FILE_UPLOAD_READ_BYTES=512000

# In Docker, POSTGRES_HOST must be the Compose service name ("pgvector").
POSTGRES_USERNAME="postgres"
POSTGRES_PASSWORD="CHANGE_ME"
POSTGRES_HOST="pgvector"
POSTGRES_PORT=5432
POSTGRES_MAIN_DATABASE="minihr"

CHUNK_CONTEXT_HEADER=false
# Fold Arabic letter variants into the embedding input only (reindex after changing).
ARABIC_NORMALIZE_EMBEDDINGS=false
# ========================= LLM Config =========================
# Choose OPENAI, COHERE, GEMINI, or NVIDIA for either backend.
# NVIDIA is the default; add the key for whichever backend you select.
GENERATION_BACKEND="NVIDIA"
EMBEDDING_BACKEND="NVIDIA"

NVIDIA_API_KEY=your_nvidia_api_key_here
NVIDIA_BASE_URL="https://integrate.api.nvidia.com/v1"

GENERATION_MODEL_ID="nvidia/nemotron-3.5-super-vl-120b-a12b"
EMBEDDING_MODEL_ID="nvidia/nemotron-3.5-embed-1b"
EMBEDDING_MODEL_SIZE=1024

OPENAI_API_KEY="sk-your-openai-key"
OPENAI_API_URL="https://openrouter.ai/api/v1"
COHERE_API_KEY="your-cohere-key"
GEMINI_API_KEY="your-gemini-key"


INPUT_DAFAULT_MAX_CHARACTERS=1024
GENERATION_DAFAULT_MAX_TOKENS=800
GENERATION_DAFAULT_TEMPERATURE=0.1
# Per-request timeout for generation and embedding calls.
LLM_REQUEST_TIMEOUT_SECONDS=30

# ========================= Vector DB Config =========================

VECTOR_DB_DISTANCE_METHOD="cosine"
VECTOR_DB_PGVEC_INDEX_THRESHOLD=100
VECTOR_DB_PGVEC_HNSW_EF_SEARCH=40

# ========================= Template Config =========================
PRIMARY_LANG="en"
DEFAULT_LANG="en"

# ========================= Retrieval Config =========================
# Answers are refused when the best retrieval score is below this value.
MIN_RETRIEVAL_SCORE=0.21
# Merge vector and PostgreSQL full-text ranks with reciprocal rank fusion.
HYBRID_SEARCH_ENABLED=false
HYBRID_SEARCH_CANDIDATE_LIMIT=30
HYBRID_RRF_K=60
# Optional local lexical reranking of the retrieved candidate set.
RERANK_ENABLED=false
RERANK_CANDIDATE_LIMIT=20

# ========================= Celery Task Queue Config =========================
CELERY_BROKER_URL="amqp://CHANGE_ME_USER:CHANGE_ME@rabbitmq:5672/CHANGE_ME_VHOST"
CELERY_RESULT_BACKEND="redis://:CHANGE_ME@redis:6379/0"
CELERY_TASK_SERIALIZER="json"
CELERY_TASK_TIME_LIMIT=600
CELERY_TASK_ACKS_LATE=false
CELERY_WORKER_CONCURRENCY=2
CELERY_FLOWER_PASSWORD="CHANGE_ME"
FLOWER_AUTH_USER="admin"
