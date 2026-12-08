# Retrieval improvements (Part 9)

These measurements use the 98-case synthetic NileBridge dataset in
`evals/golden_real.json`, the configured NVIDIA embedding and generation stack,
project `1`, department `1`, `top-k=5`, and
`MIN_RETRIEVAL_SCORE=0.21`. Each row is one live run. Raw result JSON is kept
under the git-ignored `evals/results/` directory.

| Configuration | Recall@5 | Hit@5 | MRR | Refusal precision | Refusal recall | Refusal F1 | Mean search latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Vector only | 0.9592 | 0.9796 | 0.8793 | 0.8889 | 1.0 | 0.9412 | 224.8 ms |
| Hybrid (RRF) | **0.9796** | 0.9796 | 0.9213 | 0.8889 | 1.0 | 0.9412 | 244.6 ms |
| Vector + local reranker | **0.9847** | **1.0** | **0.9456** | 0.8889 | 1.0 | 0.9412 | 246.5 ms |

Search latency includes the query embedding request and database retrieval. It
is not answer-generation latency. These are single runs, not repeated samples,
and no significance test was performed.

## Hybrid search (Task 9.2)

- Every dynamic vector collection has a generated `text_search tsvector`
  column using `to_tsvector('simple', text)` and a GIN index.
- New collections create the column and index during collection creation.
  Existing collections are upgraded by the idempotent
  `tasks.maintenance.ensure_keyword_indexes` task.
- The vector and keyword branches share the same project, active generation,
  department/General, retired-chunk, and metadata filters inside SQL.
- Results are merged with reciprocal rank fusion (`k=60`, candidate depth 30).
  A chunk that matches both branches appears once in the fused ranking.
- The API `score` remains the first-stage vector similarity. `rrf_score`,
  `vector_rank`, `keyword_rank`, and `keyword_score` are retained in chunk
  metadata for debugging.

The keyword branch recovered exact-term cases that vector-only retrieval missed,
including `NB-EN-036` and `NB-EN-041` (Recall@5 `0.0 -> 1.0`), while refusal
metrics were unchanged. Hybrid search remains opt-in because enabling it on an
existing database requires the keyword-index maintenance task; this avoids
breaking deployments that have not run that task yet.

## Metadata filters (Task 9.4)

`POST /api/v1/nlp/index/search/{project_id}` and
`POST /api/v1/nlp/index/answer/{project_id}` accept optional `language`
(`ar`/`en`), `doc_type`, and `as_of` (ISO date) fields. All filters are applied
inside the database query before `LIMIT`, alongside the department/General
scope.

Live checks against the 54-chunk test collection:

| Filter | Result |
| --- | --- |
| none | 50 rows (query limit 50; 54 active chunks exist), both languages |
| `language=ar` | 27 rows, Arabic only |
| `doc_type=policy` | 50 rows, all `policy` |
| `as_of=2026-11-30` | 0 rows |
| `as_of=2026-12-01` | 50 rows |
| all three filters | 27 rows |

`as_of` excludes documents whose `effective_date` is later than the requested
date and keeps chunks with no effective date. It does not yet select the latest
version among several applicable versions; the current corpus has one effective
date per chunk.

## Local reranker (Task 9.3)

The reranker is local, deterministic, and dependency-free. It fetches up to 20
candidates and reorders them using normalised first-stage vector score, query
term overlap, and an exact phrase bonus, then keeps the best 5. It preserves
the original chunk IDs, metadata, and vector scores. It makes no external
provider calls, so HR text is not sent to a third-party reranking service.

The measured reranking run reached Hit@5 `1.0` and MRR `0.9456` without changing
refusal metrics, at roughly 22 ms additional retrieval latency. It remains
opt-in: it is a lexical reranker, not a semantic cross-encoder, and the
synthetic corpus has not established that it generalises to paraphrased
questions with little term overlap.

## Limitations

- The corpus is synthetic and bilingual, not a real employer handbook.
- The keyword branch uses PostgreSQL's `simple` configuration for both
  languages. It does not claim language-specific Arabic stemming or
  tokenisation quality.
- The `0.21` threshold is provisional. Only one unanswerable case lies in the
  low-score calibration band, and the threshold report is not a probability
  calibration.
- Human answer-correctness and semantic citation-support review remain pending
  (`0/98` reviewed). Citation-ID validity is enforced by the application but
  does not prove that a citation supports a generated claim.
- Retrieval metrics measure retrieval and rerank ordering only; they are not a
  measure of answer correctness.

## Reproduce

```bash
# Vector-only baseline at 0.21
MIN_RETRIEVAL_SCORE=0.21 src/.venv/bin/python evals/run_real_eval.py \
  --project-id 1 --department-id 1 --top-k 5 \
  --output evals/results/real_eval_threshold_021_20261207.json \
  --confirm-live-calls

# Hybrid
HYBRID_SEARCH_ENABLED=true MIN_RETRIEVAL_SCORE=0.21 \
  src/.venv/bin/python evals/run_real_eval.py \
  --project-id 1 --department-id 1 --top-k 5 \
  --output evals/results/real_eval_hybrid_021_20261207.json \
  --confirm-live-calls

# Local reranker
RERANK_ENABLED=true MIN_RETRIEVAL_SCORE=0.21 \
  src/.venv/bin/python evals/run_real_eval.py \
  --project-id 1 --department-id 1 --top-k 5 \
  --output evals/results/real_eval_rerank_021_20261207.json \
  --confirm-live-calls
```
