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