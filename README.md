# RAG-Hr-Assistant

Retrieval-Augmented Generation (RAG) service for HR policy documents. Upload
PDF or UTF-8 TXT policies, assign each to a department or the shared General
scope, index them into PostgreSQL (pgvector), and ask questions that are
answered from the indexed content through OpenAI, Cohere, Google Gemini, or
NVIDIA's OpenAI-compatible endpoint.

> **Status:** the v1 policy copilot is implemented: ingestion with duplicate
> checks, department/General scoping, chunking, staged index generations,
> semantic/hybrid search with metadata filters and optional local reranking,
> cited answers with low-confidence refusal, conversation history, shared
> API-key auth, request IDs, structured answer audit lines, a local UI, offline
> tests, and offline plus live evaluation suites. There is no hosted demo. All
> values in example env files are placeholders, not secrets.

## Features

- Per-project upload of PDF or UTF-8 TXT files with content-type, size,
  magic-byte/UTF-8, normalized-filename and SHA-256 content-hash checks.
- Department or General document scope. Uploads must choose one; missing or
  soft-deleted departments are rejected. General documents are visible to every
  department.
- Overlap-aware chunking that preserves `source` and `page` metadata, supports
  optional `doc_type`, `effective_date` and `language` metadata, and skips
  duplicate chunks by content hash per asset.
- Embeddings and generation through OpenAI, Cohere, Google Gemini, or NVIDIA,
  selected by a provider factory.
- Vector storage in PostgreSQL + pgvector. Each project has a table named
  `vectors_<embedding_size>_<project_id>`; rows are scoped to the project's
  active index generation, with an HNSW index created after the configured row
  threshold.
- Semantic search with optional hybrid keyword fusion, metadata filters and
  local reranking.
- **Cited answers:** every grounded answer returns citations with chunk ID,
  document, page, section, effective date, language, score and a quoted
  snippet. Citation IDs must refer to retrieved context.
- **Refusal:** retrievals below `MIN_RETRIEVAL_SCORE`, or generation results
  that fail citation validation, are refused instead of producing a possibly
  wrong answer.
- **Answer status:** responses distinguish `answered`, `limited`, and `refused`
  outcomes; `low_confidence` remains the refusal flag.
- **Conversations:** completed turns are stored per project and department, and
  recent history is reused for follow-up questions. Follow-ups with references
  such as "it" or "they" are rewritten into standalone search questions.
- Shared API-key authentication on the data and NLP endpoints, plus request IDs
  and one structured audit line per answer request. Audit lines never include
  question, answer, or prompt text.
- A plain HTML/JS local UI for asking questions, searching, inspecting the
  index, uploading, processing, and pushing indexes.
- Background processing with Celery (file processing, indexing, maintenance,
  workflow) over Redis or RabbitMQ, with idempotent task records, staged index
  generations and conflict detection for concurrent runs.
- Prometheus metrics, an optional Flower dashboard, and a Compose stack with
  Nginx, pgvector, RabbitMQ, Redis and Grafana.
- A 15-question offline golden evaluation with hit@5, citation-validity and
  refusal-accuracy metrics, plus a 98-case synthetic live-pipeline evaluation
  runner.

## API overview

All functional routes are under `/api/v1`. `GET /` redirects to the local UI.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/` | App name and version (unauthenticated) |
| `GET` | `/health` | Liveness probe returning `{"status": "ok"}` (unauthenticated) |
| `GET` | `/api/v1/data/departments` | List active departments |
| `POST` | `/api/v1/data/upload/{project_id}` | Upload a document |
| `POST` | `/api/v1/data/process/{project_id}` | Chunk uploaded documents (Celery task) |
| `POST` | `/api/v1/data/process-and-push/{project_id}` | Chunk and index in one workflow |
| `POST` | `/api/v1/nlp/index/push/{project_id}` | Index existing chunks |
| `GET` | `/api/v1/nlp/index/info/{project_id}` | Vector collection info |
| `POST` | `/api/v1/nlp/index/search/{project_id}` | Semantic search |
| `POST` | `/api/v1/nlp/index/answer/{project_id}` | Cited RAG answer |

Except for `/`, `/health` and `/api/v1/`, endpoints require the `X-API-Key`
header when `API_KEY` is configured. The `/ui/` page itself is public, but its
API calls still need the key. Interactive docs:
<http://localhost:8000/docs>.

### Uploads and departments

Uploads are multipart form data. Each file must include either `department_id`
or `is_general=true`; `doc_type`, `effective_date`, and `language` (`auto`,
`ar`, or `en`) are optional metadata. Files are limited by `FILE_ALLOWED_TYPES`
and `FILE_MAX_SIZE`.

There is currently no department CRUD API. Create departments directly in the
database, then list them with `GET /api/v1/data/departments`:

```sql
INSERT INTO departments (department_uuid, name)
VALUES (gen_random_uuid(), 'People Operations');
```

Search and answer requests require a `department_id`, so at least one active
department must exist even when all documents are General.

### Search and answer requests

Search and answer requests accept `text`, `limit` (1-50), and `department_id`,
plus optional `language` (`ar` or `en`), `doc_type`, and `as_of` (ISO date)
fields. The filters are applied inside the database query before the result
limit, together with the project, active generation and department/General
filters. `as_of` keeps undated chunks and excludes documents whose
`effective_date` is later than the requested date; it does not yet pick the
latest policy version.

The answer endpoint also accepts an optional `conversation_id` (UUID). Without
one, a new conversation is created when the first completed turn is saved. With
an existing conversation, its recent history is used for follow-ups; a
conversation cannot change department. Only completed answers and refusals are
saved, not upstream failures.

The answer endpoint returns:

```json
{
  "signal": "rag_answer_success",
  "answer": "Employees are entitled to 25 days of paid annual leave.",
  "citations": [
    {
      "chunk_id": 7,
      "asset_name": "leave_policy.txt",
      "doc_type": "POLICY",
      "page": 2,
      "section": null,
      "effective_date": "2026-02-01",
      "language": "en",
      "score": 0.81,
      "quote": "Full-time employees are entitled to 25 days of paid annual leave..."
    }
  ],
  "low_confidence": false,
  "confidence_reason": "retrieval_threshold_and_citation_ids_valid",
  "answer_status": "answered",
  "upstream_error": null,
  "conversation_id": "00000000-0000-0000-0000-000000000000"
}
```

A refused question returns `signal: "rag_answer_refused"`, a short refusal
answer, empty or supporting citations, `low_confidence: true`, and
`answer_status` `refused` or `limited`. An upstream provider failure returns
HTTP 502 with `upstream_error` set and no saved conversation turn. There is no
hosted demo and no public demo endpoint.

### Retrieval options

When `HYBRID_SEARCH_ENABLED=true`, the provider merges vector and PostgreSQL
full-text ranks with reciprocal rank fusion. The API `score` remains the vector
similarity; the response also exposes `rrf_score`, `vector_rank`,
`keyword_rank` and `keyword_score` in chunk metadata for debugging. Keyword
search uses the `simple` text-search configuration, which is shared by the
synthetic English/Arabic evaluation corpus but does not provide
language-specific stemming. New collections get the keyword column and index
automatically; run `tasks.maintenance.ensure_keyword_indexes` once before
enabling hybrid search on an existing database.

`RERANK_ENABLED=true` reorders a wider candidate set with a local, deterministic
lexical reranker. It makes no external provider calls and preserves the original
chunk IDs, metadata and first-stage vector scores. It is not a semantic
cross-encoder.

Requests and responses carry an `X-Request-ID` (supplied or generated), and each
answer request emits one structured `rag_answer` audit line with the request ID,
project/department/conversation/generation IDs, citation chunk IDs, confidence
state, upstream error, and latency.

## Quick start with Docker

The Compose stack runs FastAPI, Celery worker/beat, Flower, PostgreSQL with
pgvector, RabbitMQ, Redis, Nginx, Prometheus and Grafana.

```bash
cd docker

cp env/.env.example.app env/.env.app
cp env/.env.example.postgres env/.env.postgres
cp env/.env.example.rabbitmq env/.env.rabbitmq
cp env/.env.example.redis env/.env.redis
cp env/.env.example.grafana env/.env.grafana
cp env/.env.example.postgres-exporter env/.env.postgres-exporter

# Edit env/.env.app: replace every CHANGE_ME and add the key for the selected
# provider. The examples default to NVIDIA, but OpenAI, Cohere and Gemini are
# also supported.
docker compose up --build
```

Useful URLs:

| Service | URL |
| --- | --- |
| Local UI | <http://localhost:8000/ui/> |
| API docs | <http://localhost:8000/docs> |
| Nginx | <http://localhost> |
| Flower | <http://localhost:5555> |
| RabbitMQ management | <http://localhost:15672> |
| Grafana | <http://localhost:3000> |
| Prometheus | <http://localhost:9090> |

Migrations run automatically from `docker/minihr/entrypoint.sh` before the API
starts. Create a department (or upload General documents) before asking
questions.

## Local development

Dependencies are pinned to versions installed from binary wheels on Python
3.14, the version used by the Docker image and CI. On Void Linux the system
Python is externally managed, so a venv is required:

```bash
cd src
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
pip install --only-binary=:all: -r requirements.txt
```

Then:

```bash
cp .env.example .env
# edit .env: replace CHANGE_ME values, set API_KEY and add provider keys

# Host-run uvicorn needs the backing services on their published ports
# (5400/5672/6379). Create the Compose env files as in "Quick start" first,
# then point src/.env at localhost instead of the Docker service names:
docker compose -f docker/docker-compose.yml up -d pgvector rabbitmq redis

# From the repository root:
alembic -c src/models/db_schemes/mini_hr/alembic.ini upgrade head

# Generate synthetic policies for trying the pipeline locally:
python scripts/generate_sample_data.py

cd src
uvicorn main:app --reload
```

Open <http://localhost:8000/ui/>, enter the `API_KEY` from your `.env` and a
project ID, and ask a question about an uploaded document. Generated policy
files live in `assets/sample-data/` and are ignored by git; pass `--force` to
the generator to overwrite them.

See [docs/void-linux.md](docs/void-linux.md) for the full native setup,
including PostgreSQL, Redis, migrations, Celery, and pgvector.

## Configuration

Configuration is read from environment variables and/or a `.env` file. Start
from `src/.env.example` for local development and
`docker/env/.env.example.app` for Compose. The two examples are kept in sync.

Key settings:

- `APP_NAME` / `APP_VERSION`: application identity.
- `API_KEY`: shared key required on data/NLP routes. Empty disables auth for
  trusted local development only.
- `METRICS_PATH`: Prometheus endpoint path (default `/metrics`).
- `FILE_ALLOWED_TYPES` / `FILE_MAX_SIZE`: accepted MIME types and size limit in
  MB.
- `GENERATION_BACKEND` / `EMBEDDING_BACKEND`: `OPENAI`, `COHERE`, `GEMINI`, or
  `NVIDIA`. The matching API key (`OPENAI_API_KEY`, `COHERE_API_KEY`,
  `GEMINI_API_KEY`, or `NVIDIA_API_KEY`) is required.
- `NVIDIA_BASE_URL`: NVIDIA OpenAI-compatible API base URL.
- `GENERATION_MODEL_ID` / `EMBEDDING_MODEL_ID` / `EMBEDDING_MODEL_SIZE`:
  provider model selection and vector size. Changing the embedding size changes
  the project collection name and requires reindexing.
- `LLM_REQUEST_TIMEOUT_SECONDS`: per-request timeout for generation and
  embedding calls (default `30`).
- `POSTGRES_*`: relational database connection.
- `MIN_RETRIEVAL_SCORE`: lowest accepted retrieval score (default `0.21`,
  calibrated for the configured embedding model).
- `HYBRID_SEARCH_ENABLED`: merge vector and PostgreSQL full-text ranks with
  reciprocal rank fusion (default `false`).
- `HYBRID_SEARCH_CANDIDATE_LIMIT` / `HYBRID_RRF_K`: hybrid candidate depth and
  RRF constant (defaults `30` and `60`).
- `RERANK_ENABLED` / `RERANK_CANDIDATE_LIMIT`: optional local lexical reranking
  of retrieved candidates (default disabled, candidate depth `20`).
- `CHUNK_CONTEXT_HEADER`: prepend chunk metadata to embedding input only
  (default `false`; reindex after changing).
- `ARABIC_NORMALIZE_EMBEDDINGS`: fold Arabic diacritics and letter variants in
  embedding input only (default `false`; reindex after changing).
- `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND`: task queue endpoints.
- `FLOWER_AUTH_USER` / `CELERY_FLOWER_PASSWORD`: Flower dashboard credentials.
- `PRIMARY_LANG` / `DEFAULT_LANG`: prompt language (`en` or `ar`).

## Project layout

```text
src/
  main.py                 FastAPI app, UI mount and startup wiring
  celery_app.py           Celery app, queues, routes, beat schedule
  routes/                 HTTP endpoints
  routes/schemes/         Request schemas
  controllers/            Upload, chunking, retrieval and RAG orchestration
  models/                 SQLAlchemy models, DAOs, answer/citation models
  models/db_schemes/      Schemas and Alembic migrations
  stores/llm/             OpenAI, Cohere, Gemini, NVIDIA providers and prompts
  stores/vectordb/        PostgreSQL/pgvector provider
  tasks/                  Celery tasks and process/index workflow
  utils/                  Metrics, idempotency, hashing, text and Arabic helpers
  ui/                     Plain HTML/CSS/JS local UI
docker/                   Dockerfile, Compose stack, service env examples
docs/                     Native Void Linux setup and retrieval measurements
scripts/                  Synthetic sample-data generator
evals/                    Offline/live evaluation runners and golden datasets
tests/                    Offline pytest suite and PostgreSQL integration tests
.github/workflows/ci.yml  Compile, test and evaluation workflow
```

## Development checks

From the repository root, with the venv activated:

```bash
python -m compileall -q src
python -m pytest -q
python evals/run_eval.py
```

The test and offline evaluation suites use fake LLM and embedding clients and
need no database or API keys. CI runs compile, offline pytest and offline
evaluation on pushes and pull requests to `main`. A separate live job exercises
the 98-case synthetic NileBridge corpus with a 10-case smoke subset; it runs on
`main` pushes and same-repository pull requests when the `NVIDIA_API_KEY`
repository secret is available.

`evals/run_real_eval.py` is the manual live runner and requires
`--confirm-live-calls`; see
[evals/README_real_eval.md](evals/README_real_eval.md) for the corpus and its
limitations.

## Dependencies

- Python 3.14 is the tested runtime in the Docker image and CI.
- Every dependency is pinned in `src/requirements.txt`. Install with
  `--only-binary=:all:` to avoid source builds.
- Document loading and splitting are implemented directly with PyMuPDF and the
  standard library; LangChain is not used.
- `psycopg2-binary` is used because the Docker image does not install
  `libpq-dev`.
- Test tooling (`pytest`, `pytest-asyncio`, `httpx`) is pinned in the same file.

## Roadmap

- Department-management API and role-based access control.
- Durable audit storage and PII redaction (the current audit is a structured log
  line).
- Latest-effective-policy selection for `as_of`; the current filter only
  excludes documents dated after the requested date.
- Human answer-correctness and semantic citation-support review on a
  non-synthetic corpus.
- Language-specific full-text search and a semantic cross-encoder reranker;
  current keyword search uses PostgreSQL's `simple` configuration and the
  reranker is lexical.
- Recruiting and onboarding products (out of v1 scope).
- No hosted demo or public demo endpoint is planned.

## Security

- Never commit `.env` files, API keys, uploaded documents or database dumps.
- All committed values are placeholders; replace every `CHANGE_ME` before any
  deployment and set a non-empty `API_KEY`.
- Audit log lines intentionally omit question, answer, prompt and document text.
- If a real key or password was ever committed, rotate it and purge the git
  history; a force-push alone does not guarantee removal from GitHub.
- Keep the API behind Nginx and do not expose it publicly without authentication.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
