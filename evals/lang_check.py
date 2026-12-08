"""List answers whose language differs from the question's language.

Usage: python evals/lang_check.py evals/results/threshold_021.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

AR = re.compile(r"[؀-ۿ]")
LAT = re.compile(r"[A-Za-z]")


def arabic_share(text: str) -> float:
    ar, lat = len(AR.findall(text)), len(LAT.findall(text))
    return ar / (ar + lat) if (ar + lat) else 0.5


def main(path: str) -> None:
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    checked = bad = 0
    for case in report["cases"]:
        text = ((case.get("answer") or {}).get("text") or "").strip()
        if not text:
            continue
        checked += 1
        share = arabic_share(text)
        asked_arabic = bool(AR.search(case["question"]))
        if (asked_arabic and share < 0.6) or (not asked_arabic and share > 0.2):
            bad += 1
            print(
                f"{case['case_id']}  arabic_share={share:.2f}\n"
                f"   Q: {case['question']}\n"
                f"   A: {text[:160]}"
            )
    print(f"\nchecked {checked} answers, {bad} in the wrong language")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
