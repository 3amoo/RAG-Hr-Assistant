import asyncio

import pytest

from controllers import NLPController
from stores.llm.templates.template_parser import TemplateParser

from fakes import FakeEmbedding, FakeGeneration, FakeProject, FakeVectorDB, document
import json


def _answer_json(chunk_id=1, text="Here is the answer."):
    return json.dumps({"answer": text, "citation_chunk_ids": [chunk_id], "refusal": False})


# Arabic test inputs stay escaped so source code and comments remain English.
ARABIC_QUERY = "\u0645\u0627 \u0647\u064a \u0633\u064a\u0627\u0633\u0629 \u0627\u0644\u0625\u062c\u0627\u0632\u0629\u061f"
ENGLISH_QUERY = "What is the annual leave policy?"
ENGLISH_DOCUMENT = "Annual leave is 25 days."
ARABIC_DOCUMENT = "\u0627\u0644\u0625\u062c\u0627\u0632\u0629 \u0627\u0644\u0633\u0646\u0648\u064a\u0629 25 \u064a\u0648\u0645\u064b\u0627."


class RecordingGeneration(FakeGeneration):
    def __init__(self, answer="Here is the answer."):
        super().__init__(answer)
        self.calls = []

    async def generate_text(self, prompt, chat_history=None):
        self.calls.append(
            {
                "prompt": prompt,
                "chat_history": list(chat_history or []),
            }
        )
        # Return a valid JSON answer that cites the first available chunk in prompt.
        import re
        ids = [int(m) for m in re.findall(r"SOURCE CHUNK ID: (\d+)", prompt)]
        if ids:
            return type(self.result)(
                text=json.dumps({"answer": "Here is the answer.", "citation_chunk_ids": [ids[0]], "refusal": False}),
                finish_reason="STOP",
                truncated=False,
            )
        return self.result


def make_controller(documents, shared_parser, generation):
    return NLPController(
        vectordb_client=FakeVectorDB(documents),
        generation_client=generation,
        embedding_client=FakeEmbedding(),
        template_parser=shared_parser,
    )


def expected_prompt(language, key, variables=None):
    return TemplateParser(language=language, default_language="en").get(
        "rag", key, variables
    )


def sent_system_prompt(generation):
    return generation.calls[0]["chat_history"][0]["content"]


@pytest.mark.asyncio
async def test_arabic_question_selects_arabic_instructions():
    shared_parser = TemplateParser(language="en", default_language="en")
    generation = RecordingGeneration()
    controller = make_controller(
        [document(ENGLISH_DOCUMENT, 0.9, chunk_id=1)],
        shared_parser,
        generation,
    )

    await controller.answer_rag_question(
        FakeProject(), ARABIC_QUERY, generation_id="test-gen", department_id=1
    )

    call = generation.calls[0]
    assert sent_system_prompt(generation) == expected_prompt("ar", "system_prompt")
    assert call["prompt"].startswith(
        expected_prompt(
            "ar",
            "document_prompt",
            {"doc_num": 1, "chunk_id": 1, "chunk_text": ENGLISH_DOCUMENT},
        )
    )
    assert call["prompt"].endswith(
        expected_prompt("ar", "footer_prompt", {"query": ARABIC_QUERY})
    )


@pytest.mark.asyncio
async def test_english_question_selects_english_instructions():
    shared_parser = TemplateParser(language="ar", default_language="en")
    generation = RecordingGeneration()
    controller = make_controller(
        [document(ENGLISH_DOCUMENT, 0.9, chunk_id=1)],
        shared_parser,
        generation,
    )

    await controller.answer_rag_question(
        FakeProject(), ENGLISH_QUERY, generation_id="test-gen", department_id=1
    )

    call = generation.calls[0]
    assert sent_system_prompt(generation) == expected_prompt("en", "system_prompt")
    assert call["prompt"].endswith(
        expected_prompt("en", "footer_prompt", {"query": ENGLISH_QUERY})
    )


@pytest.mark.asyncio
async def test_arabic_question_with_english_documents_uses_arabic_instructions():
    shared_parser = TemplateParser(language="en", default_language="en")
    generation = RecordingGeneration()
    controller = make_controller(
        [document(ENGLISH_DOCUMENT, 0.9, chunk_id=1)],
        shared_parser,
        generation,
    )

    await controller.answer_rag_question(
        FakeProject(), ARABIC_QUERY, generation_id="test-gen", department_id=1
    )

    call = generation.calls[0]
    assert sent_system_prompt(generation) == expected_prompt("ar", "system_prompt")
    assert ENGLISH_DOCUMENT in call["prompt"]


@pytest.mark.asyncio
async def test_english_question_with_arabic_documents_uses_english_instructions():
    shared_parser = TemplateParser(language="ar", default_language="en")
    generation = RecordingGeneration()
    controller = make_controller(
        [document(ARABIC_DOCUMENT, 0.9, chunk_id=1)],
        shared_parser,
        generation,
    )

    await controller.answer_rag_question(
        FakeProject(), ENGLISH_QUERY, generation_id="test-gen", department_id=1
    )

    call = generation.calls[0]
    assert sent_system_prompt(generation) == expected_prompt("en", "system_prompt")
    assert ARABIC_DOCUMENT in call["prompt"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query, language",
    [
        (ARABIC_QUERY, "ar"),
        (ENGLISH_QUERY, "en"),
    ],
)
@pytest.mark.parametrize(
    "documents",
    [
        [],
        [document("Weak match.", 0.1)],
    ],
    ids=["no-retrieval", "below-threshold"],
)
async def test_refusal_message_uses_question_language(query, language, documents):
    shared_parser = TemplateParser(language="en", default_language="en")
    generation = RecordingGeneration()
    controller = make_controller(documents, shared_parser, generation)

    result = await controller.answer_rag_question(
        FakeProject(), query, generation_id="test-gen", department_id=1
    )

    assert result.low_confidence is True
    assert result.citations == []
    assert result.answer == expected_prompt(language, "refusal_message")
    assert generation.calls == []


@pytest.mark.asyncio
async def test_concurrent_questions_keep_their_own_language():
    shared_parser = TemplateParser(language="en", default_language="en")
    arabic_generation = RecordingGeneration()
    english_generation = RecordingGeneration()
    arabic_controller = make_controller(
        [document(ENGLISH_DOCUMENT, 0.9, chunk_id=1)],
        shared_parser,
        arabic_generation,
    )
    english_controller = make_controller(
        [document(ARABIC_DOCUMENT, 0.9, chunk_id=2)],
        shared_parser,
        english_generation,
    )

    await asyncio.gather(
        arabic_controller.answer_rag_question(
            FakeProject(), ARABIC_QUERY, generation_id="test-gen-ar", department_id=1
        ),
        english_controller.answer_rag_question(
            FakeProject(), ENGLISH_QUERY, generation_id="test-gen-en", department_id=1
        ),
    )

    assert sent_system_prompt(arabic_generation) == expected_prompt(
        "ar", "system_prompt"
    )
    assert sent_system_prompt(english_generation) == expected_prompt(
        "en", "system_prompt"
    )
    assert shared_parser.language == "en"
