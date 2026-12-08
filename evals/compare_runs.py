"""Compare two real-eval result files and list wrongly refused questions.

Usage:
  python evals/compare_runs.py evals/results/baseline_00.json evals/results/arabic_on.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def numeric(summary: dict | None) -> dict[str, float]:
    return {
        key: float(value)
        for key, value in (summary or {}).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }


def print_table(title: str, before: dict | None, after: dict | None) -> None:
    a, b = numeric(before), numeric(after)
    keys = [key for key in a if key in b]
    if not keys:
        return
    print(f"\n== {title} ==")
    print(f"{'metric':36} {'before':>9} {'after':>9} {'change':>9}")
    for key in keys:
        print(f"{key:36} {a[key]:9.4f} {b[key]:9.4f} {b[key] - a[key]:+9.4f}")


def wrongly_refused(report: dict) -> list[dict]:
    rows = []
    for case in report.get("cases", []):
        answer = case.get("answer") or {}
        if answer.get("refusal_correct") is False and not answer.get("expected_refusal"):
            docs = case.get("retrieved_documents") or []
            rows.append({
                "case_id": case.get("case_id"),
                "language": case.get("language"),
                "category": case.get("category"),
                "question": case.get("question"),
                "top_score": max((d["score"] for d in docs), default=0.0),
                "reason": answer.get("confidence_reason"),
            })
    return rows


def main(before_path: str, after_path: str) -> None:
    before, after = load(before_path), load(after_path)

    print_table("overall", before.get("summary"), after.get("summary"))

    by_before = before.get("summary_by_language") or {}
    by_after = after.get("summary_by_language") or {}
    for language in sorted(set(by_before) & set(by_after)):
        print_table(f"language: {language}", by_before[language], by_after[language])

    old_cfg = before.get("configuration") or {}
    new_cfg = after.get("configuration") or {}
    changed = {
        key: (old_cfg.get(key), new_cfg.get(key))
        for key in set(old_cfg) | set(new_cfg)
        if old_cfg.get(key) != new_cfg.get(key)
    }
    if changed:
        print("\n== configuration differences ==")
        for key, (old, new) in sorted(changed.items()):
            print(f"{key}: {old} -> {new}")

    print(f"\n== wrongly refused in AFTER run ({after_path}) ==")
    for row in sorted(wrongly_refused(after), key=lambda r: r["top_score"]):
        print(
            f"[{row['language']}] {row['case_id']} top_score={row['top_score']:.3f} "
            f"reason={row['reason']}\n    {row['question']}"
        )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
