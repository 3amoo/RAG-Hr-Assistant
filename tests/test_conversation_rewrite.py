import pytest

from controllers import NLPController
from stores.llm.templates.template_parser import TemplateParser
from stores.llm.LLMModels import GenerationResult

from fakes import FakeProject, FakeVectorDB, document
import json


class RecordingEmbedding:
    embedding_size = 1024

    def __init__(self):
        self.texts = []

    async def embed_text(self, text, document_type=None):
        self.texts.append(text)
        return [[0.1] * self.embedding_size]


class SequencedGeneration:
    enums = type("E", (), {"SYSTEM": type("R", (), {"value": "system"})()})()

    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    def process_text(self, text):
        return text

    def construct_prompt(self, prompt, role):
        return {"role": role, "content": prompt}

    async def generate_text(self, prompt, chat_history=None):
        self.calls.append({"prompt": prompt, "chat_history": list(chat_history or [])})
        if not self._results:
            raise AssertionError("No more fake generation results")
        return self._results.pop(0)


def _answer_json(chunk_id=1, text="Here is the answer."):
    return json.dumps({"answer": text, "citation_chunk_ids": [chunk_id], "refusal": False})


@pytest.mark.asyncio
async def test_independent_question_does_not_trigger_rewrite():
    embedding = RecordingEmbedding()
    generation = SequencedGeneration([
        GenerationResult(text=_answer_json(chunk_id=1), finish_reason="STOP", truncated=False),
    ])
    controller = NLPController(
        vectordb_client=FakeVectorDB([document("Annual leave is 25 days.", 0.9, chunk_id=1)]),
        generation_client=generation,
        embedding_client=embedding,
        template_parser=TemplateParser(language="en", default_language="en"),
    )

    result = await controller.answer_rag_question(
        FakeProject(),
        "What is the annual leave policy?",
        generation_id="gen-1",
        department_id=1,
        conversation_history=[{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}],
    )

    assert result.low_confidence is False
    assert len(generation.calls) == 1  # answer only, no rewrite
    assert embedding.texts == ["What is the annual leave policy?"]
    # original question is in the final prompt
    assert "What is the annual leave policy?" in generation.calls[0]["prompt"]


@pytest.mark.asyncio
async def test_follow_up_rewrites_for_retrieval_but_keeps_original_question():
    embedding = RecordingEmbedding()
    generation = SequencedGeneration([
        GenerationResult(text="annual leave increase after five years", finish_reason="STOP", truncated=False),
        GenerationResult(text=_answer_json(chunk_id=1, text="It increases after five years."), finish_reason="STOP", truncated=False),
    ])
    controller = NLPController(
        vectordb_client=FakeVectorDB([document("After five years annual leave becomes 30 days.", 0.9, chunk_id=1)]),
        generation_client=generation,
        embedding_client=embedding,
        template_parser=TemplateParser(language="en", default_language="en"),
    )

    history = [
        {"role": "user", "content": "What is the annual leave policy?"},
        {"role": "assistant", "content": "Annual leave is 25 days."},
    ]
    result = await controller.answer_rag_question(
        FakeProject(),
        "Does it increase after five years?",
        generation_id="gen-1",
        department_id=1,
        conversation_history=history,
    )

    assert result.low_confidence is False
    assert len(generation.calls) == 2
    # first call is rewrite
    assert "Rewrite the current follow-up" in generation.calls[0]["prompt"]
    assert "annual leave" in generation.calls[0]["prompt"].lower()
    # retrieval used rewritten text
    assert embedding.texts == ["annual leave increase after five years"]
    # final answer prompt still contains original user wording
    assert "Does it increase after five years?" in generation.calls[1]["prompt"]
    # history included in final answer chat history
    final_history = generation.calls[1]["chat_history"]
    assert any(m.get("content") == "Annual leave is 25 days." for m in final_history)


@pytest.mark.asyncio
async def test_arabic_follow_up_triggers_rewrite():
    embedding = RecordingEmbedding()
    generation = SequencedGeneration([
        GenerationResult(text="سياسة الإجازة السنوية للحالات الخاصة", finish_reason="STOP", truncated=False),
        GenerationResult(text=_answer_json(chunk_id=1, text="إجابة"), finish_reason="STOP", truncated=False),
    ])
    controller = NLPController(
        vectordb_client=FakeVectorDB([document("نص", 0.9, chunk_id=1)]),
        generation_client=generation,
        embedding_client=embedding,
        template_parser=TemplateParser(language="ar", default_language="en"),
    )

    result = await controller.answer_rag_question(
        FakeProject(),
        "وماذا عن الحالات الخاصة؟",
        generation_id="gen-1",
        department_id=1,
        conversation_history=[{"role": "user", "content": "ما هي سياسة الإجازة؟"}, {"role": "assistant", "content": "25 يومًا"}],
    )

    assert result.low_confidence is False
    assert len(generation.calls) == 2
    assert embedding.texts == ["سياسة الإجازة السنوية للحالات الخاصة"]


@pytest.mark.asyncio
async def test_empty_or_truncated_rewrite_falls_back_to_original_query():
    embedding = RecordingEmbedding()
    generation = SequencedGeneration([
        GenerationResult(text="   ", finish_reason="STOP", truncated=False),  # empty rewrite
        GenerationResult(text=_answer_json(chunk_id=1), finish_reason="STOP", truncated=False),
    ])
    controller = NLPController(
        vectordb_client=FakeVectorDB([document("Relevant.", 0.9, chunk_id=1)]),
        generation_client=generation,
        embedding_client=embedding,
        template_parser=TemplateParser(language="en", default_language="en"),
    )

    original = "Does it increase after five years?"
    result = await controller.answer_rag_question(
        FakeProject(),
        original,
        generation_id="gen-1",
        department_id=1,
        conversation_history=[{"role": "user", "content": "annual leave"}, {"role": "assistant", "content": "25 days"}],
    )

    assert result.low_confidence is False
    assert embedding.texts == [original]

    # truncated rewrite also falls back
    embedding2 = RecordingEmbedding()
    generation2 = SequencedGeneration([
        GenerationResult(text="annual leave increase", finish_reason="MAX_TOKENS", truncated=True),
        GenerationResult(text=_answer_json(chunk_id=1), finish_reason="STOP", truncated=False),
    ])
    controller2 = NLPController(
        vectordb_client=FakeVectorDB([document("Relevant.", 0.9, chunk_id=1)]),
        generation_client=generation2,
        embedding_client=embedding2,
        template_parser=TemplateParser(language="en", default_language="en"),
    )
    result2 = await controller2.answer_rag_question(
        FakeProject(),
        original,
        generation_id="gen-1",
        department_id=1,
        conversation_history=[{"role": "user", "content": "annual leave"}, {"role": "assistant", "content": "25 days"}],
    )
    assert result2.low_confidence is False
    assert embedding2.texts == [original]
