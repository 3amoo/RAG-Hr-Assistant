#!/usr/bin/env python3
"""Create a Markdown review sheet and CSV score template from an eval result.

Task 10.4 requires a human to score each generated answer for correctness and
each citation set for semantic support. This script only prepares the review
material; it never calls a model or changes the result JSON.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _format_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def _requested_cases(report: dict[str, Any], only: str) -> list[dict[str, Any]]:
    cases = report.get("cases", [])

    if only == "pending":
        return [
            case
            for case in cases
            if not case.get("upstream_error")
            and (case.get("human_review") or {}).get("answer_correct") is None
        ]
    if only == "mismatches":
        return [
            case
            for case in cases
            if (case.get("answer") or {}).get("refusal_correct") is False
        ]
    if only == "errors":
        return [case for case in cases if case.get("upstream_error")]
    return list(cases)


def _summary_block(report: dict[str, Any]) -> list[str]:
    summary = report.get("summary") or {}
    project = report.get("project") or {}
    dataset = report.get("dataset") or {}
    config = report.get("configuration") or {}

    lines = [
        "# Human review sheet",
        "",
        "Score every answer and citation set on this scale:",
        "",
        "- `0` — incorrect, unsupported, or important facts missing.",
        "- `1` — partly correct but a condition, exception, or important detail is missing.",
        "- `2` — correct and complete for the question.",
        "",
        "For semantic citation support:",
        "",
        "- `0` — the citations do not support the answer.",
        "- `1` — some claims are supported but an important claim is not.",
        "- `2` — all important claims are supported by the cited chunks.",
        "",
        "Do not infer semantic support from citation IDs alone. Leave a score blank",
        "while the case is still unreviewed.",
        "",
        "## Run context",
        "",
        f"- Dataset: {_format_value(dataset.get('dataset_id'))} "
        f"v{_format_value(dataset.get('dataset_version'))}",
        f"- Cases selected: {_format_value(dataset.get('case_count_selected'))}",
        f"- Project / department: {_format_value(project.get('project_id'))} / "
        f"{_format_value(project.get('department_id'))}",
        f"- Embedding: {_format_value(config.get('embedding_backend'))} / "
        f"{_format_value(config.get('embedding_model'))}",
        f"- Generation: {_format_value(config.get('generation_backend'))} / "
        f"{_format_value(config.get('generation_model'))}",
        f"- Top K: {_format_value(config.get('top_k'))}",
        "",
        "## Automated summary",
        "",
        f"- Mean Recall@K: {_format_value(summary.get('mean_recall_at_k'))}",
        f"- Hit@K rate: {_format_value(summary.get('hit_at_k_rate'))}",
        f"- MRR: {_format_value(summary.get('mrr'))}",
        f"- Refusal precision: {_format_value(summary.get('refusal_precision'))}",
        f"- Refusal recall: {_format_value(summary.get('refusal_recall'))}",
        f"- Refusal F1: {_format_value(summary.get('refusal_f1'))}",
        f"- Upstream errors: {_format_value(summary.get('upstream_error_count'))}",
        "",
        "Do not treat these automated numbers as a final quality claim until the",
        "human review scores are complete.",
        "",
    ]
    return lines


def _case_block(case: dict[str, Any]) -> list[str]:
    answer = case.get("answer") or {}
    retrieval = case.get("retrieval_metrics") or {}
    review = case.get("human_review") or {}
    matched = retrieval.get("matched_evidence") or []

    lines = [
        f"## {case.get('case_id')} — {case.get('category')} ({case.get('language')})",
        "",
        f"- Expected refusal: {_format_value(case.get('expected_refusal'))}",
        f"- Actual refusal: {_format_value(answer.get('actual_refusal'))}",
        f"- Refusal correct: {_format_value(answer.get('refusal_correct'))}",
        f"- Recall@K: {_format_value(retrieval.get('recall_at_k'))}",
        f"- Hit@K: {_format_value(retrieval.get('hit_at_k'))}",
        f"- Reciprocal rank: {_format_value(retrieval.get('reciprocal_rank'))}",
        f"- Upstream error: {_format_value(case.get('upstream_error'))}",
    ]

    if matched:
        evidence_text = ", ".join(
            f"{item.get('document_id')} {item.get('section_id')} (rank {item.get('rank')})"
            for item in matched
        )
        lines.append(f"- Matched evidence: {evidence_text}")

    lines.extend([
        "",
        f"**Question:** {case.get('question')}",
        "",
        "**Reference answer:**",
        "",
        f"> {case.get('reference_answer')}",
        "",
        "**Generated answer:**",
        "",
        f"> {(answer.get('text') or '—').replace(chr(10), chr(10) + '> ')}",
        "",
    ])

    citations = answer.get("citations") or []
    lines.append("**Citations:**")
    lines.append("")
    if citations:
        for index, citation in enumerate(citations, start=1):
            quote = (citation.get("quote") or "—").replace("\n", " ")
            lines.append(
                f"{index}. {citation.get('asset_name')} — "
                f"{citation.get('section')} "
                f"(page {_format_value(citation.get('page'))}, "
                f"score {_format_value(citation.get('score'))})"
            )
            lines.append(f"   - Quote: {quote}")
    else:
        lines.append("_No citations returned._")
    lines.append("")

    lines.extend([
        "**Human scores:**",
        "",
        f"- Answer correctness (0–2): {_format_value(review.get('answer_correct'))}",
        f"- Semantic citation support (0–2): "
        f"{_format_value(review.get('semantic_citation_support'))}",
        f"- Notes: {_format_value(review.get('notes'))}",
        "",
        "---",
        "",
    ])
    return lines


def build_markdown(report: dict[str, Any], only: str) -> str:
    cases = _requested_cases(report, only)
    lines = _summary_block(report)
    lines.append(f"Cases in this sheet: {len(cases)}")
    lines.append("")
    for case in cases:
        lines.extend(_case_block(case))
    return "\n".join(lines)


def write_csv(report: dict[str, Any], only: str, destination: Path) -> None:
    cases = _requested_cases(report, only)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["case_id", "answer_correct", "semantic_citation_support", "notes"]
        )
        for case in cases:
            review = case.get("human_review") or {}
            writer.writerow([
                case.get("case_id"),
                review.get("answer_correct") or "",
                review.get("semantic_citation_support") or "",
                review.get("notes") or "",
            ])


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a human review sheet")
    parser.add_argument("results", type=Path, help="Real evaluation result JSON")
    parser.add_argument(
        "--only",
        choices=("all", "pending", "mismatches", "errors"),
        default="pending",
        help="Subset to include (default: pending).",
    )
    parser.add_argument(
        "--markdown",
        type=Path,
        help="Markdown output path (default: <results>_review.md).",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        help="CSV score template path (default: <results>_review.csv).",
    )
    args = parser.parse_args()

    if not args.results.is_file():
        parser.error(f"Result file not found: {args.results}")

    report = json.loads(args.results.read_text(encoding="utf-8"))
    stem = args.results.with_suffix("")
    markdown_path = args.markdown or Path(f"{stem}_review.md")
    csv_path = args.csv or Path(f"{stem}_review.csv")

    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(build_markdown(report, args.only), encoding="utf-8")
    write_csv(report, args.only, csv_path)

    print(f"Markdown review sheet: {markdown_path}")
    print(f"CSV score template: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
