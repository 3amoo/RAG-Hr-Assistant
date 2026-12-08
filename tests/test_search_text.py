from utils.search_text import build_keyword_query, tokenize


def test_tokenize_drops_short_tokens_stopwords_and_punctuation():
    assert tokenize("What is the HR-17 harassment policy?") == {
        "hr",
        "17",
        "harassment",
        "policy",
    }


def test_tokenize_handles_arabic_terms():
    assert tokenize("متى تُطلب الشهادة الطبية؟") == {"تطلب", "الشهادة", "الطبية"}


def test_build_keyword_query_joins_sorted_terms_with_or():
    assert build_keyword_query("What is the HR-17 policy?") == "17 OR hr OR policy"


def test_build_keyword_query_returns_empty_for_only_stopwords():
    assert build_keyword_query("what is the") == ""
