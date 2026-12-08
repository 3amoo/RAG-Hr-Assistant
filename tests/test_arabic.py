from utils.arabic import normalize_arabic_for_search as n

def test_arabic_normalization():
    assert n("الإجَازَة") == n("الاجازة")
    assert n("كــتاب") == "كتاب"
    assert n("على") == n("علي")
    assert n("Policy HR-12  ") == "Policy HR-12"
