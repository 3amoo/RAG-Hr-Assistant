from controllers.NLPController import NLPController

status = NLPController._answer_status

def test_not_a_refusal_is_answered():
    assert status("anything", False, 1) == "answered"

def test_refusal_without_citations_is_refused():
    assert status("some long explanation about the policy text", True, 0) == "refused"

def test_standard_sentence_only_stays_refused():
    assert status("لم ترد هذه المعلومة في المستندات المقدمة.", True, 1) == "refused"
    assert status("The provided documents do not state this.", True, 1) == "refused"

def test_substantive_limitation_is_limited():
    assert status(
        "لا تحدد المستندات مدة إخطار موحدة عند الاستقالة؛ وتحدد المدة بالعقد والقانون الإلزامي فقط.",
        True, 2,
    ) == "limited"
    assert status(
        "The handbook sets no universal notice period; it is set by the agreement and mandatory law.",
        True, 1,
    ) == "limited"
