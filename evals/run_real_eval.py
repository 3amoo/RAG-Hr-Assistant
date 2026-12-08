#!/usr/bin/env python3
"""Run the NileBridge golden dataset through the real RAG pipeline.

This runner uses the configured embedding provider, PostgreSQL/pgvector, and
configured generation provider. It is intentionally manual because it makes
live provider calls and may incur cost.

Example:
    python evals/run_real_eval.py \
        --project-id 1 --department-id 2 \
        --case-id NB-EN-001 --confirm-live-calls

For the complete 98-case dataset, omit --case-id but keep the explicit
--confirm-live-calls flag.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

DATASET_PATH = ROOT / "evals" / "golden_real.json"
_SECTION_PATTERN = re.compile(r"\bHR[-–](\d{2})\b", re.IGNORECASE)
_COLLECTION_PATTERN = re.compile(r"^vectors_\d+_\d+$")


def extract_section_id(value: Any) -> str | None:
    """Extract a stable HR section code from stored heading metadata."""
    if value is None:
        return None
    match = _SECTION_PATTERN.search(str(value))
    return f"HR-{match.group(1)}" if match else None


def _metadata_matches_evidence(
    metadata: dict[str, Any],
    evidence: dict[str, Any],
    corpus_documents: dict[str, dict[str, Any]],
) -> bool:
    """Match a chunk to a logical document + section reference in the dataset.

    The database's random-prefixed asset filename is deliberately not used as
    a stable identifier. The two corpus documents are bound using explicit
    language and effective-date metadata, then matched by section identifier.
    """
    document = corpus_documents.get(evidence.get("document_id"))
    if document is None:
        raise ValueError(
            f"Unknown expected document_id: {evidence.get('document_id')!r}"
        )

    expected_language = document.get("language")
    expected_date = document.get("effective_date")
    actual_language = metadata.get("language")
    actual_date = metadata.get("effective_date")
    actual_section = metadata.get("section_id") or metadata.get("section")

    return (
        actual_language == expected_language
        and actual_date == expected_date
        and extract_section_id(actual_section) == evidence.get("section_id")
    )


def calculate_retrieval_metrics(
    retrieved_documents: list[dict[str, Any]],
    expected_evidence: list[dict[str, Any]],
    corpus_documents: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Calculate true Recall@K, Hit@K and MRR from section-level evidence.

    Every expected evidence item counts toward Recall@K. Hit@K is true when at
    least one expected evidence item is retrieved. MRR uses the first rank of
    any expected evidence item. `retrieved_documents` must already be sorted
    best rank first, as returned by PGVectorProvider.
    """
    if not expected_evidence:
        return {
            "expected_evidence_count": 0,
            "retrieved_evidence_count": 0,
            "recall_at_k": None,
            "hit_at_k": None,
            "reciprocal_rank": None,
            "matched_evidence": [],
        }

    evidence_ranks: dict[tuple[str, str], int] = {}
    for evidence in expected_evidence:
        key = (evidence["document_id"], evidence["section_id"])
        for rank, retrieved in enumerate(retrieved_documents, start=1):
            metadata = retrieved.get("metadata") or {}
            if _metadata_matches_evidence(metadata, evidence, corpus_documents):
                evidence_ranks[key] = rank
                break

    matched = [
        {
            "document_id": document_id,
            "section_id": section_id,
            "rank": rank,
        }
        for (document_id, section_id), rank in evidence_ranks.items()
    ]
    first_rank = min(evidence_ranks.values()) if evidence_ranks else None
    retrieved_count = len(evidence_ranks)

    return {
        "expected_evidence_count": len(expected_evidence),
        "retrieved_evidence_count": retrieved_count,
        "recall_at_k": retrieved_count / len(expected_evidence),
        "hit_at_k": retrieved_count > 0,
        "reciprocal_rank": (1.0 / first_rank) if first_rank else 0.0,
        "matched_evidence": sorted(
            matched,
            key=lambda item: (item["rank"], item["document_id"], item["section_id"]),
        ),
    }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _score_2_rate(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(1.0 for value in values if value == 2) / len(values)


def _refusal_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Calculate precision/recall/F1 for refusing when refusal is expected."""
    expected = [bool(row["expected_refusal"]) for row in rows]
    actual = [bool(row["actual_refusal"]) for row in rows]
    true_positive = sum(want and got for want, got in zip(expected, actual))
    false_positive = sum(not want and got for want, got in zip(expected, actual))
    false_negative = sum(want and not got for want, got in zip(expected, actual))
    true_negative = sum(not want and not got for want, got in zip(expected, actual))

    precision = (
        true_positive / (true_positive + false_positive)
        if true_positive + false_positive
        else None
    )
    recall = (
        true_positive / (true_positive + false_negative)
        if true_positive + false_negative
        else None
    )
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    accuracy = (
        (true_positive + true_negative) / len(rows) if rows else None
    )
    return {
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "confusion": {
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "true_negative": true_negative,
        },
    }


def summarize_human_review(case_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize the Task 10.4 answer and citation review scores.

    Unreviewed scores stay null. Cases with an upstream error are not counted
    as pending review because no generated answer exists to review.
    """
    reviewable = [item for item in case_results if not item.get("upstream_error")]
    answer_scores: list[float] = []
    citation_scores: list[float] = []
    pending = 0

    for item in reviewable:
        review = item.get("human_review") or {}
        answer_score = review.get("answer_correct")
        citation_score = review.get("semantic_citation_support")
        if answer_score is None:
            pending += 1
        else:
            answer_scores.append(float(answer_score))
        if citation_score is not None:
            citation_scores.append(float(citation_score))

    return {
        "reviewable_case_count": len(reviewable),
        "reviewed_case_count": len(answer_scores),
        "pending_case_count": pending,
        "mean_answer_correctness": _mean(answer_scores),
        "answer_correctness_score_2_rate": _score_2_rate(answer_scores),
        "mean_semantic_citation_support": _mean(citation_scores),
        "semantic_citation_support_score_2_rate": _score_2_rate(citation_scores),
    }


def summarize_case_results(case_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate retrieval, refusal and human-review metrics separately."""
    retrieval_rows = [
        item["retrieval_metrics"]
        for item in case_results
        if item.get("retrieval_metrics") is not None
        and item["retrieval_metrics"].get("recall_at_k") is not None
    ]
    refusal_rows = [
        item["answer"]
        for item in case_results
        if item.get("answer") is not None
        and item["answer"].get("actual_refusal") is not None
    ]
    refusal_metrics = _refusal_metrics(refusal_rows)
    human_review = summarize_human_review(case_results)

    return {
        "case_count": len(case_results),
        "retrieval_case_count": len(retrieval_rows),
        "mean_recall_at_k": _mean(
            [float(item["recall_at_k"]) for item in retrieval_rows]
        ),
        "hit_at_k_rate": _mean(
            [1.0 if item["hit_at_k"] else 0.0 for item in retrieval_rows]
        ),
        "mrr": _mean(
            [float(item["reciprocal_rank"]) for item in retrieval_rows]
        ),
        "refusal_case_count": len(refusal_rows),
        "refusal_accuracy": refusal_metrics["accuracy"],
        "refusal_precision": refusal_metrics["precision"],
        "refusal_recall": refusal_metrics["recall"],
        "refusal_f1": refusal_metrics["f1"],
        "refusal_confusion": refusal_metrics["confusion"],
        "upstream_error_count": sum(
            1 for item in case_results if item.get("upstream_error")
        ),
        "human_answer_correctness": human_review["mean_answer_correctness"],
        "human_semantic_citation_support": human_review[
            "mean_semantic_citation_support"
        ],
        "human_review": human_review,
        "note": (
            "Retrieval and refusal metrics are automated. Answer correctness and "
            "semantic citation support require human review."
        ),
    }


def _document_to_result_row(document: Any) -> dict[str, Any]:
    metadata = getattr(document, "metadata", None) or {}
    return {
        "chunk_id": getattr(document, "chunk_id", None),
        "score": float(getattr(document, "score", 0.0)),
        "metadata": dict(metadata),
    }


def _load_dataset() -> dict[str, Any]:
    if not DATASET_PATH.is_file():
        raise FileNotFoundError(
            f"Missing {DATASET_PATH}. Copy the Task 10.1 dataset package first."
        )
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    if not isinstance(dataset.get("cases"), list) or not dataset["cases"]:
        raise ValueError("golden_real.json must contain a non-empty 'cases' list")
    return dataset


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", type=int, required=True)
    parser.add_argument("--department-id", type=int, required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--language", choices=("all", "en", "ar"), default="all")
    parser.add_argument(
        "--case-id",
        action="append",
        dest="case_ids",
        help="Run only this case ID; may be supplied more than once.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=ROOT / "src" / ".env",
        help="Environment file (default: src/.env). Shell environment values take precedence.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Output JSON path (default: evals/results/real_eval_<timestamp>.json).",
    )
    parser.add_argument(
        "--min-hit-at-k",
        type=float,
        help="Exit with code 1 if the hit@k rate is below this value (0-1).",
    )
    parser.add_argument(
        "--min-refusal-accuracy",
        type=float,
        help="Exit with code 1 if refusal accuracy is below this value (0-1).",
    )
    parser.add_argument(
        "--confirm-live-calls",
        action="store_true",
        help="Required acknowledgement that real embedding/generation calls will run.",
    )
    args = parser.parse_args()
    if args.project_id < 1 or args.department_id < 1:
        parser.error("--project-id and --department-id must be positive integers")
    if args.top_k < 1 or args.top_k > 100:
        parser.error("--top-k must be between 1 and 100")
    if not args.confirm_live_calls:
        parser.error(
            "This command makes live provider calls. Add --confirm-live-calls "
            "after checking the project, department and selected cases."
        )
    return args


async def _load_and_validate_run_context(
    db_client: Any,
    project_id: int,
    department_id: int,
    dataset: dict[str, Any],
    collection_name: str,
    generation_id: Any,
) -> tuple[Any, dict[str, dict[str, Any]]]:
    """Validate project, department and both indexed corpus assets before API calls."""
    from sqlalchemy import select, text
    from models.db_schemes import Asset, DataChunk, Department, Project

    if not _COLLECTION_PATTERN.fullmatch(collection_name):
        raise ValueError(f"Unexpected generated collection name: {collection_name!r}")

    async with db_client() as session:
        project_row = await session.get(Project, project_id)
        if project_row is None:
            raise RuntimeError(f"Project {project_id} does not exist")
        if not project_row.active_generation_id:
            raise RuntimeError(
                f"Project {project_id} has no active index generation. Process and index the corpus first."
            )
        if str(project_row.active_generation_id) != str(generation_id):
            raise RuntimeError("Active generation changed while preparing the evaluation")

        department = await session.get(Department, department_id)
        if department is None or department.deleted_at is not None:
            raise RuntimeError(f"Department {department_id} does not exist or is inactive")

        assets_result = await session.execute(
            select(Asset).where(Asset.asset_project_id == project_id)
        )
        project_assets = assets_result.scalars().all()
        visible_assets = [
            asset for asset in project_assets
            if (
                asset.department_id == department_id
                or (asset.department_id is None and asset.is_general is True)
            )
        ]

        corpus_bindings: dict[str, dict[str, Any]] = {}
        quoted_collection = f'"{collection_name}"'

        for corpus_document in dataset["corpus_documents"]:
            document_id = corpus_document["document_id"]
            expected_language = corpus_document["language"]
            expected_date = corpus_document["effective_date"]
            matching_assets = []
            for asset in visible_assets:
                config = asset.asset_config if isinstance(asset.asset_config, dict) else {}
                if (
                    config.get("language") == expected_language
                    and config.get("effective_date") == expected_date
                ):
                    matching_assets.append(asset)

            if len(matching_assets) != 1:
                raise RuntimeError(
                    f"Expected exactly one visible uploaded asset for {document_id} "
                    f"(language={expected_language}, effective_date={expected_date}); "
                    f"found {len(matching_assets)}. Upload the split corpus files with "
                    "explicit language and effective-date metadata, and use the selected "
                    "department or General scope."
                )

            asset = matching_assets[0]
            vector_sections_result = await session.execute(
                text(
                    f"""
                    SELECT DISTINCT
                        v.metadata ->> 'section' AS section,
                        v.metadata ->> 'language' AS language,
                        v.metadata ->> 'effective_date' AS effective_date
                    FROM {quoted_collection} AS v
                    JOIN chunks AS c ON c.chunk_id = v.chunk_id
                    WHERE v.generation_id = :generation_id
                      AND c.chunk_project_id = :project_id
                      AND c.chunk_asset_id = :asset_id
                      AND c.chunk_retired_at IS NULL
                      AND c.chunk_batch_id IS NULL
                    """
                ),
                {
                    "generation_id": str(generation_id),
                    "project_id": project_id,
                    "asset_id": asset.asset_id,
                },
            )
            vector_metadata_rows = vector_sections_result.fetchall()
            bad_metadata_rows = [
                row for row in vector_metadata_rows
                if row.language != expected_language or row.effective_date != expected_date
            ]
            if not vector_metadata_rows or bad_metadata_rows:
                raise RuntimeError(
                    f"Indexed vector metadata for {document_id} does not consistently "
                    f"contain language={expected_language!r} and effective_date={expected_date!r}. "
                    "Reprocess and re-index the file with explicit upload metadata."
                )

            indexed_sections = {
                section_id
                for row in vector_metadata_rows
                if (section_id := extract_section_id(row.section)) is not None
            }
            missing_sections = sorted(set(corpus_document["sections"]) - indexed_sections)
            if missing_sections:
                raise RuntimeError(
                    f"The active index is missing section metadata for {document_id}: "
                    f"{', '.join(missing_sections)}. Reprocess and index the two corpus "
                    "files after confirming section metadata is preserved."
                )

            # Also verify that the current chunk rows exist for this asset.
            chunk_count = await session.scalar(
                select(DataChunk.chunk_id)
                .where(
                    DataChunk.chunk_project_id == project_id,
                    DataChunk.chunk_asset_id == asset.asset_id,
                    DataChunk.chunk_retired_at.is_(None),
                    DataChunk.chunk_batch_id.is_(None),
                )
                .limit(1)
            )
            if chunk_count is None:
                raise RuntimeError(
                    f"No current chunks exist for corpus asset {asset.asset_name!r}"
                )

            corpus_bindings[document_id] = {
                "asset_id": asset.asset_id,
                "asset_name": asset.asset_name,
                "language": expected_language,
                "effective_date": expected_date,
                "department_id": asset.department_id,
                "is_general": bool(asset.is_general),
                "indexed_sections": sorted(indexed_sections),
            }

        return SimpleNamespace(project_id=project_id), corpus_bindings


async def _assert_generation_unchanged(
    db_client: Any,
    project_id: int,
    expected_generation_id: Any,
) -> None:
    """Abort rather than mixing results if an index activation occurs mid-run."""
    from sqlalchemy import select
    from models.db_schemes import Project

    async with db_client() as session:
        current_generation_id = await session.scalar(
            select(Project.active_generation_id).where(Project.project_id == project_id)
        )
    if str(current_generation_id) != str(expected_generation_id):
        raise RuntimeError(
            "The project's active generation changed during evaluation. "
            "Do not run indexing/reset concurrently; discard this partial run and start again."
        )


async def _run(args: argparse.Namespace) -> int:
    from dotenv import load_dotenv

    if args.env_file.exists():
        load_dotenv(args.env_file, override=False)

    # Import application settings/providers only after the environment file is loaded.
    from sqlalchemy import select
    from sqlalchemy.engine import URL
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from controllers import NLPController
    from helpers.config import get_settings
    from stores.llm.LLMProviderFactory import LLMProviderFactory
    from stores.llm.templates.template_parser import TemplateParser
    from stores.vectordb.providers.PGVectorProvider import PGVectorProvider

    dataset = _load_dataset()
    cases = dataset["cases"]
    if args.language != "all":
        cases = [case for case in cases if case["language"] == args.language]
    if args.case_ids:
        requested = set(args.case_ids)
        known = {case["id"] for case in cases}
        missing = sorted(requested - known)
        if missing:
            raise ValueError(f"Unknown or filtered-out case IDs: {', '.join(missing)}")
        cases = [case for case in cases if case["id"] in requested]
    if not cases:
        raise ValueError("No evaluation cases were selected")

    settings = get_settings()
    database_url = URL.create(
        drivername="postgresql+asyncpg",
        username=settings.POSTGRES_USERNAME,
        password=settings.POSTGRES_PASSWORD,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_MAIN_DATABASE,
    )
    db_engine = create_async_engine(database_url, pool_pre_ping=True)
    db_client = sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    generation_client = None
    embedding_client = None
    vectordb_client = None
    try:
        llm_factory = LLMProviderFactory(settings)

        generation_client = llm_factory.create(provider=settings.GENERATION_BACKEND)
        generation_client.set_generation_model(model_id=settings.GENERATION_MODEL_ID)

        embedding_client = llm_factory.create(provider=settings.EMBEDDING_BACKEND)
        embedding_client.set_embedding_model(
            model_id=settings.EMBEDDING_MODEL_ID,
            embedding_size=settings.EMBEDDING_MODEL_SIZE,
        )

        vectordb_client = PGVectorProvider(
            db_client=db_client,
            distance_method=settings.VECTOR_DB_DISTANCE_METHOD,
            default_vector_size=settings.EMBEDDING_MODEL_SIZE,
            index_threshold=settings.VECTOR_DB_PGVEC_INDEX_THRESHOLD,
            hnsw_ef_search=settings.VECTOR_DB_PGVEC_HNSW_EF_SEARCH,
            hybrid_search_enabled=settings.HYBRID_SEARCH_ENABLED,
            hybrid_candidate_limit=settings.HYBRID_SEARCH_CANDIDATE_LIMIT,
            rrf_k=settings.HYBRID_RRF_K,
        )
        await vectordb_client.connect()

        async with db_client() as session:
            from models.db_schemes import Project
            project_row = await session.get(Project, args.project_id)
            if project_row is None:
                raise RuntimeError(f"Project {args.project_id} does not exist")
            active_generation_id = project_row.active_generation_id
        if not active_generation_id:
            raise RuntimeError(
                f"Project {args.project_id} has no active generation. Index both corpus files first."
            )

        collection_name = f"vectors_{settings.EMBEDDING_MODEL_SIZE}_{args.project_id}"
        project, corpus_bindings = await _load_and_validate_run_context(
            db_client=db_client,
            project_id=args.project_id,
            department_id=args.department_id,
            dataset=dataset,
            collection_name=collection_name,
            generation_id=active_generation_id,
        )

        controller = NLPController(
            vectordb_client=vectordb_client,
            generation_client=generation_client,
            embedding_client=embedding_client,
            template_parser=TemplateParser(
                language=settings.PRIMARY_LANG,
                default_language=settings.DEFAULT_LANG,
            ),
        )

        corpus_documents = {
            item["document_id"]: item for item in dataset["corpus_documents"]
        }
        case_results: list[dict[str, Any]] = []
        for index, case in enumerate(cases, start=1):
            print(f"[{index}/{len(cases)}] {case['id']} ({case['language']})", flush=True)
            case_started = time.perf_counter()

            await _assert_generation_unchanged(
                db_client, args.project_id, active_generation_id
            )
            search_started = time.perf_counter()
            retrieved = await controller.search_vector_db_collection(
                project=project,
                text=case["question"],
                limit=args.top_k,
                generation_id=str(active_generation_id),
                department_id=args.department_id,
            )
            search_ms = (time.perf_counter() - search_started) * 1000
            await _assert_generation_unchanged(
                db_client, args.project_id, active_generation_id
            )

            if retrieved is None:
                case_results.append({
                    "case_id": case["id"],
                    "scenario_id": case.get("scenario_id"),
                    "language": case["language"],
                    "category": case["category"],
                    "question": case["question"],
                    "expected_evidence": case["expected_evidence"],
                    "retrieval_metrics": None,
                    "retrieved_documents": [],
                    "answer": None,
                    "upstream_error": "retrieval_failed_or_embedding_failed",
                    "latency_ms": {"search": round(search_ms, 2)},
                    "human_review": {"status": "pending", "answer_correct": None,
                                     "semantic_citation_support": None, "notes": None},
                })
                continue

            retrieved_rows = [_document_to_result_row(item) for item in retrieved]
            retrieval_metrics = calculate_retrieval_metrics(
                retrieved_documents=retrieved_rows,
                expected_evidence=case["expected_evidence"],
                corpus_documents=corpus_documents,
            )

            answer_started = time.perf_counter()
            answer_result = await controller.answer_rag_question(
                project=project,
                query=case["question"],
                limit=args.top_k,
                generation_id=str(active_generation_id),
                department_id=args.department_id,
                retrieved_documents=retrieved,
            )
            answer_ms = (time.perf_counter() - answer_started) * 1000

            actual_refusal = (
                None
                if answer_result.low_confidence is None or answer_result.upstream_error
                else bool(answer_result.low_confidence)
            )
            refusal_correct = (
                None
                if actual_refusal is None
                else actual_refusal == bool(case["expected_refusal"])
            )
            answer_payload = {
                "text": answer_result.answer,
                "expected_refusal": bool(case["expected_refusal"]),
                "actual_refusal": actual_refusal,
                "refusal_correct": refusal_correct,
                "confidence_reason": answer_result.confidence_reason,
                "upstream_error": answer_result.upstream_error,
                "citations": [item.model_dump() for item in answer_result.citations],
                "citation_note": (
                    "Citation IDs are constrained to retrieved chunks by the controller; "
                    "this does not establish semantic citation support."
                ),
            }
            case_results.append({
                "case_id": case["id"],
                "scenario_id": case.get("scenario_id"),
                "language": case["language"],
                "category": case["category"],
                "question": case["question"],
                "reference_answer": case["reference_answer"],
                "expected_refusal": bool(case["expected_refusal"]),
                "expected_evidence": case["expected_evidence"],
                "retrieval_metrics": retrieval_metrics,
                "retrieved_documents": retrieved_rows,
                "answer": answer_payload,
                "upstream_error": answer_result.upstream_error,
                "latency_ms": {
                    "search": round(search_ms, 2),
                    "answer_generation_and_validation": round(answer_ms, 2),
                    "total": round((time.perf_counter() - case_started) * 1000, 2),
                },
                "human_review": {
                    "status": "pending",
                    "answer_correct": None,
                    "semantic_citation_support": None,
                    "notes": None,
                },
            })

        grouped: dict[str, dict[str, list[dict[str, Any]]]] = {
            "language": defaultdict(list),
            "category": defaultdict(list),
        }
        for result in case_results:
            grouped["language"][result["language"]].append(result)
            grouped["category"][result["category"]].append(result)

        output_path = args.output
        if output_path is None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            output_path = ROOT / "evals" / "results" / f"real_eval_{stamp}.json"
        elif not output_path.is_absolute():
            output_path = ROOT / output_path
        output_path.parent.mkdir(parents=True, exist_ok=True)

        report = {
            "run_type": "real_pipeline_baseline",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "dataset": {
                "dataset_id": dataset.get("dataset_id"),
                "dataset_version": dataset.get("dataset_version"),
                "case_count_selected": len(cases),
            },
            "project": {
                "project_id": args.project_id,
                "department_id": args.department_id,
                "active_generation_id": str(active_generation_id),
            },
            "corpus_bindings": corpus_bindings,
            "configuration": {
                "embedding_backend": settings.EMBEDDING_BACKEND,
                "embedding_model": settings.EMBEDDING_MODEL_ID,
                "generation_backend": settings.GENERATION_BACKEND,
                "generation_model": settings.GENERATION_MODEL_ID,
                "embedding_size": settings.EMBEDDING_MODEL_SIZE,
                "distance_method": settings.VECTOR_DB_DISTANCE_METHOD,
                "minimum_retrieval_score": settings.MIN_RETRIEVAL_SCORE,
                "hybrid_search_enabled": settings.HYBRID_SEARCH_ENABLED,
                "hybrid_search_candidate_limit": settings.HYBRID_SEARCH_CANDIDATE_LIMIT,
                "hybrid_rrf_k": settings.HYBRID_RRF_K,
                "rerank_enabled": settings.RERANK_ENABLED,
                "rerank_candidate_limit": settings.RERANK_CANDIDATE_LIMIT,
                "top_k": args.top_k,
            },
            "summary": summarize_case_results(case_results),
            "summary_by_language": {
                key: summarize_case_results(value)
                for key, value in grouped["language"].items()
            },
            "summary_by_category": {
                key: summarize_case_results(value)
                for key, value in grouped["category"].items()
            },
            "metric_definitions": {
                "recall_at_k": "Number of expected evidence sections retrieved divided by all expected evidence sections for the case.",
                "hit_at_k": "Whether at least one expected evidence section was retrieved.",
                "mrr": "Mean reciprocal rank of the first retrieved expected evidence section.",
                "refusal_accuracy": "Agreement between expected_refusal and the controller low_confidence refusal flag; upstream errors are excluded.",
                "refusal_precision": "Of the cases the controller refused, the share where refusal was expected.",
                "refusal_recall": "Of the cases where refusal was expected, the share the controller refused.",
                "refusal_f1": "Harmonic mean of refusal precision and recall.",
                "semantic_citation_support": "Not automatically measured; requires human review.",
            },
            "cases": case_results,
        }
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        summary = report["summary"]
        print("\nReal RAG pipeline baseline (no automatic quality threshold applied)")
        print(f"Cases: {summary['case_count']}")
        print(f"Recall@{args.top_k}: {summary['mean_recall_at_k']}")
        print(f"Hit@{args.top_k}: {summary['hit_at_k_rate']}")
        print(f"MRR: {summary['mrr']}")
        print(f"Refusal precision: {summary['refusal_precision']}")
        print(f"Refusal recall: {summary['refusal_recall']}")
        print(f"Refusal F1: {summary['refusal_f1']}")
        print(f"Refusal accuracy: {summary['refusal_accuracy']}")
        print(f"Upstream errors: {summary['upstream_error_count']}")
        human = summary["human_review"]
        print(
            "Human review: "
            f"{human['reviewed_case_count']}/{human['reviewable_case_count']} reviewed, "
            f"{human['pending_case_count']} pending"
        )
        print(f"Results saved to: {output_path}")
        failures = []
        if summary["upstream_error_count"]:
            failures.append(f"{summary['upstream_error_count']} upstream error(s)")
        for label, actual, minimum in (
            ("hit@k", summary["hit_at_k_rate"], args.min_hit_at_k),
            ("refusal accuracy", summary["refusal_accuracy"], args.min_refusal_accuracy),
        ):
            if minimum is not None and (actual is None or actual < minimum):
                failures.append(f"{label} {actual} is below the minimum {minimum}")
        for failure in failures:
            print(f"GATE FAILED: {failure}", file=sys.stderr)
        return 1 if failures else 0

    finally:
        if vectordb_client is not None:
            await vectordb_client.disconnect()
        await db_engine.dispose()


def main() -> int:
    args = _parse_args()
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        print("Evaluation interrupted. No result should be treated as complete.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Real evaluation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
