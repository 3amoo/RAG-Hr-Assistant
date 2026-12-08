import pytest
from controllers.DataController import DataController


def test_clean_file_name_keeps_words_dots_and_replaces_spaces():
    controller = DataController()

    assert (
        controller.get_clean_file_name("  Annual Leave v1.2!.pdf ")
        == "Annual_Leave_v1.2.pdf"
    )


def test_clean_file_name_falls_back_when_nothing_survives():
    controller = DataController()

    assert controller.get_clean_file_name("!!!") == "upload"


def test_signature_checks():
    controller = DataController()

    assert controller.validate_file_signature("a.pdf", b"%PDF-1.7 ...")
    assert controller.validate_file_signature("a.txt", "مرحبا".encode("utf-8"))

    with pytest.raises(ValueError):
        controller.validate_file_signature("a.pdf", b"hello")
    with pytest.raises(ValueError):
        controller.validate_file_signature("a.txt", b"\xff\xfe\x00bad")
    with pytest.raises(ValueError):
        controller.validate_file_signature("a.txt", b"")
    with pytest.raises(ValueError):
        controller.validate_file_signature("a.docx", b"PK")
