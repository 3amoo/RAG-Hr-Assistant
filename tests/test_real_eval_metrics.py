from evals.run_real_eval import calculate_retrieval_metrics, summarize_case_results


CORPUS = {
    "nilebridge_hr_en": {
        "language": "en",
        "effective_date": "2026-12-01",
    },
    "nilebridge_hr_ar": {
        "language": "ar",
        "effective_date": "2026-12-01",
    },
}


def chunk(section, language="en", effective_date="2026-12-01", chunk_id=1):
    return {
        "chunk_id": chunk_id,
        "score": 0.9,
        "metadata": {
            "section": section,
            "language": language,
            "effective_date": effective_date,
        },
    }


def test_recall_hit_and_mrr_for_single_evidence_at_rank_two():
    metrics = calculate_retrieval_metrics(
        retrieved_documents=[
            chunk("HR-08 — Hybrid work", chunk_id=1),
            chunk("HR-09 — Annual leave", chunk_id=2),
        ],
        expected_evidence=[
            {"document_id": "nilebridge_hr_en", "section_id": "HR-09"}
        ],
        corpus_documents=CORPUS,
    )

    assert metrics["expected_evidence_count"] == 1
    assert metrics["retrieved_evidence_count"] == 1
    assert metrics["recall_at_k"] == 1.0
    assert metrics["hit_at_k"] is True
    assert metrics["reciprocal_rank"] == 0.5


def test_true_recall_counts_all_expected_evidence_for_multi_evidence_case():
    metrics = calculate_retrieval_metrics(
        retrieved_documents=[chunk("HR-17 — Respectful workplace")],
        expected_evidence=[
            {"document_id": "nilebridge_hr_en", "section_id": "HR-17"},
            {"document_id": "nilebridge_hr_en", "section_id": "HR-25"},
        ],
        corpus_documents=CORPUS,
    )

    assert metrics["expected_evidence_count"] == 2
    assert metrics["retrieved_evidence_count"] == 1
    assert metrics["recall_at_k"] == 0.5
    assert metrics["hit_at_k"] is True
    assert metrics["reciprocal_rank"] == 1.0


def test_unretrieved_expected_evidence_has_zero_recall_hit_and_mrr():
    metrics = calculate_retrieval_metrics(
        retrieved_documents=[chunk("HR-08 — Hybrid work")],
        expected_evidence=[
            {"document_id": "nilebridge_hr_en", "section_id": "HR-09"}
        ],
        corpus_documents=CORPUS,
    )

    assert metrics["recall_at_k"] == 0.0
    assert metrics["hit_at_k"] is False
    assert metrics["reciprocal_rank"] == 0.0


def test_evidence_matching_requires_correct_language_and_effective_date():
    wrong_language = chunk("HR-09 — Annual leave", language="ar")
    wrong_date = chunk("HR-09 — Annual leave", effective_date="2025-01-01")

    for item in (wrong_language, wrong_date):
        metrics = calculate_retrieval_metrics(
            retrieved_documents=[item],
            expected_evidence=[
                {"document_id": "nilebridge_hr_en", "section_id": "HR-09"}
            ],
            corpus_documents=CORPUS,
        )
        assert metrics["recall_at_k"] == 0.0
        assert metrics["hit_at_k"] is False


def test_arabic_section_heading_matches_the_same_stable_section_identifier():
    metrics = calculate_retrieval_metrics(
        retrieved_documents=[
            chunk("HR-09 — الإجازات السنوية والشخصية", language="ar")
        ],
        expected_evidence=[
            {"document_id": "nilebridge_hr_ar", "section_id": "HR-09"}
        ],
        corpus_documents=CORPUS,
    )

    assert metrics["recall_at_k"] == 1.0
    assert metrics["hit_at_k"] is True


def test_summary_reports_retrieval_and_refusal_separately():
    rows = [
        {
            "retrieval_metrics": {
                "recall_at_k": 0.5,
                "hit_at_k": True,
                "reciprocal_rank": 1.0,
            },
            "answer": {"refusal_correct": True},
            "upstream_error": None,
        },
        {
            "retrieval_metrics": {
                "recall_at_k": 0.0,
                "hit_at_k": False,
                "reciprocal_rank": 0.0,
            },
            "answer": {"refusal_correct": False},
            "upstream_error": None,
        },
        {
            "retrieval_metrics": None,
            "answer": None,
            "upstream_error": "embedding_failed",
        },
    ]

    summary = summarize_case_results(rows)
    assert summary["case_count"] == 3
    assert summary["retrieval_case_count"] == 2
    assert summary["mean_recall_at_k"] == 0.25
    assert summary["hit_at_k_rate"] == 0.5
    assert summary["mrr"] == 0.5
    assert summary["refusal_accuracy"] == 0.5
    assert summary["upstream_error_count"] == 1
    assert summary["human_answer_correctness"] is None
    assert summary["human_semantic_citation_support"] is None
