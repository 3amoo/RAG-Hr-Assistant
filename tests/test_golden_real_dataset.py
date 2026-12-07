import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "evals"
DATASET_PATH = EVALS / "golden_real.json"


def _load_dataset():
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def test_real_golden_dataset_has_bilingual_coverage_and_unique_ids():
    dataset = _load_dataset()
    cases = dataset["cases"]

    assert dataset["case_count"] == len(cases)
    assert len(cases) >= 30
    assert dataset["language_counts"] == {"en": 49, "ar": 49}
    assert sum(case["language"] == "en" for case in cases) == 49
    assert sum(case["language"] == "ar" for case in cases) == 49
    assert len({case["id"] for case in cases}) == len(cases)


def test_every_case_has_a_valid_answerability_contract():
    dataset = _load_dataset()

    for case in dataset["cases"]:
        assert case["question"].strip()
        assert case["reference_answer"].strip()
        assert case["expected_answerable"] is (not case["expected_refusal"])
        assert case["expected_evidence"]

        for evidence in case["expected_evidence"]:
            assert evidence["document_id"] in {
                "nilebridge_hr_en",
                "nilebridge_hr_ar",
            }
            assert evidence["section_id"].startswith("HR-")


def test_corpus_files_exist_and_exclude_reference_qa_section():
    dataset = _load_dataset()

    for document in dataset["corpus_documents"]:
        path = ROOT / document["path"]
        assert path.is_file()

        content = path.read_text(encoding="utf-8")
        assert "## HR-00" in content
        assert "## HR-26" in content
        assert not __import__("re").search(r"^## HR-27\b", content, flags=__import__("re").M)
        assert "### Case 01" not in content

        import re
        available_sections = set(re.findall(r"^## (HR-\d{2})\b", content, flags=re.M))
        expected_sections = set(document["sections"])
        assert available_sections == expected_sections


def test_language_corpus_files_are_separated():
    documents = {
        item["language"]: (ROOT / item["path"]).read_text(encoding="utf-8")
        for item in _load_dataset()["corpus_documents"]
    }

    import re

    assert not re.search(r"[\u0600-\u06FF]", documents["en"])
    assert re.search(r"[\u0600-\u06FF]", documents["ar"])


def test_all_expected_evidence_sections_exist_in_the_matching_language_corpus():
    dataset = _load_dataset()
    corpus_by_id = {
        item["document_id"]: (ROOT / item["path"]).read_text(encoding="utf-8")
        for item in dataset["corpus_documents"]
    }

    import re

    sections_by_document = {
        document_id: set(re.findall(r"^## (HR-\d{2})\b", content, flags=re.M))
        for document_id, content in corpus_by_id.items()
    }

    for case in dataset["cases"]:
        expected_document_id = (
            "nilebridge_hr_en" if case["language"] == "en" else "nilebridge_hr_ar"
        )
        for evidence in case["expected_evidence"]:
            assert evidence["document_id"] == expected_document_id
            assert evidence["section_id"] in sections_by_document[expected_document_id]


def test_unanswerable_cases_are_present_for_both_languages():
    cases = _load_dataset()["cases"]
    for language in ("en", "ar"):
        unanswerable = [
            c for c in cases
            if c["language"] == language and c["expected_answerable"] is False
        ]
        assert len(unanswerable) == 8
