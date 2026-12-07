import importlib
from types import SimpleNamespace

import pytest

from stores.llm.providers.OpenAIProvider import OpenAIProvider
from stores.llm.providers.CoHereProvider import CoHereProvider
from stores.llm.providers.GeminiProvider import GeminiProvider


# --- OpenAI (openai==3.57.0, openai.types.chat) ---

class _FakeOpenAIModels:
    def __init__(self, response=None, exc=None):
        self._response = response
        self._exc = exc
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._exc:
            raise self._exc
        return self._response


class _FakeOpenAIChat:
    def __init__(self, completions):
        self.completions = completions


class _FakeOpenAIClient:
    def __init__(self, response=None, exc=None):
        self.chat = _FakeOpenAIChat(_FakeOpenAIModels(response=response, exc=exc))


def _openai_response(*, content='{"answer":"ok","citation_chunk_ids":[1],"refusal":false}', finish_reason="stop"):
    from openai.types.chat import ChatCompletion, ChatCompletionMessage
    from openai.types.chat.chat_completion import Choice

    msg = ChatCompletionMessage(role="assistant", content=content)
    choice = Choice(index=0, message=msg, finish_reason=finish_reason)
    return ChatCompletion(
        id="chatcmpl-test",
        choices=[choice],
        created=0,
        model="gpt-test",
        object="chat.completion",
    )


@pytest.mark.asyncio
async def test_openai_normal_completion_not_truncated():
    provider = OpenAIProvider(api_key="test-key")
    provider.client = _FakeOpenAIClient(response=_openai_response(finish_reason="stop"))
    provider.set_generation_model("gpt-test")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.text == '{"answer":"ok","citation_chunk_ids":[1],"refusal":false}'
    assert result.finish_reason == "STOP"
    assert result.truncated is False


@pytest.mark.asyncio
async def test_openai_length_finish_reason_is_truncated():
    provider = OpenAIProvider(api_key="test-key")
    provider.client = _FakeOpenAIClient(
        response=_openai_response(content='{"answer":"partial"', finish_reason="length")
    )
    provider.set_generation_model("gpt-test")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.finish_reason == "LENGTH"
    assert result.truncated is True
    assert result.text == '{"answer":"partial"'


@pytest.mark.asyncio
async def test_openai_missing_finish_reason_is_safe_and_not_truncated():
    from openai.types.chat import ChatCompletion, ChatCompletionMessage
    from openai.types.chat.chat_completion import Choice

    # openai==3.57.0 declares finish_reason as a required literal on Choice.
    # Use model_construct to simulate a defensive/missing-field case without
    # claiming the SDK would emit it; provider should still handle it safely.
    msg = ChatCompletionMessage(role="assistant", content="hello")
    choice = Choice.model_construct(index=0, message=msg, finish_reason=None, logprobs=None)
    resp = ChatCompletion.model_construct(
        id="x", choices=[choice], created=0, model="gpt-test", object="chat.completion"
    )

    provider = OpenAIProvider(api_key="test-key")
    provider.client = _FakeOpenAIClient(response=resp)
    provider.set_generation_model("gpt-test")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.text == "hello"
    assert result.finish_reason is None
    assert result.truncated is False


# --- Cohere (cohere==7.3.2, cohere.types.NonStreamedChatResponse) ---

class _FakeCohereClient:
    def __init__(self, response=None, exc=None):
        self._response = response
        self._exc = exc
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        if self._exc:
            raise self._exc
        return self._response


def _cohere_response(*, text='{"answer":"ok","citation_chunk_ids":[1],"refusal":false}', finish_reason="COMPLETE"):
    from cohere.types import NonStreamedChatResponse

    return NonStreamedChatResponse(text=text, finish_reason=finish_reason)


@pytest.mark.asyncio
async def test_cohere_normal_completion_not_truncated():
    provider = CoHereProvider(api_key="test-key")
    provider.client = _FakeCohereClient(response=_cohere_response(finish_reason="COMPLETE"))
    provider.set_generation_model("command-r")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.finish_reason == "COMPLETE"
    assert result.truncated is False


@pytest.mark.asyncio
async def test_cohere_max_tokens_finish_reason_is_truncated():
    provider = CoHereProvider(api_key="test-key")
    provider.client = _FakeCohereClient(
        response=_cohere_response(text='{"answer":"partial"', finish_reason="MAX_TOKENS")
    )
    provider.set_generation_model("command-r")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.finish_reason == "MAX_TOKENS"
    assert result.truncated is True
    assert result.text == '{"answer":"partial"'


@pytest.mark.asyncio
async def test_cohere_missing_finish_reason_is_safe():
    # finish_reason omitted/None should not crash; treated as not truncated.
    from cohere.types import NonStreamedChatResponse

    resp = NonStreamedChatResponse(text="hello", finish_reason=None)
    provider = CoHereProvider(api_key="test-key")
    provider.client = _FakeCohereClient(response=resp)
    provider.set_generation_model("command-r")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.text == "hello"
    assert result.finish_reason is None
    assert result.truncated is False


# --- Gemini (google-genai==3.6.1, google.genai.types) ---

class _FakeGeminiAIOModels:
    def __init__(self, response=None, exc=None):
        self._response = response
        self._exc = exc
        self.calls = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if self._exc:
            raise self._exc
        return self._response


class _FakeGeminiClient:
    def __init__(self, response=None, exc=None):
        self.aio = SimpleNamespace(models=_FakeGeminiAIOModels(response=response, exc=exc))


def _gemini_response(*, text='{"answer":"ok","citation_chunk_ids":[1],"refusal":false}', finish_reason="STOP"):
    from google.genai.types import GenerateContentResponse, Candidate, Content, Part

    cand = Candidate(
        content=Content(role="model", parts=[Part(text=text)]),
        finish_reason=finish_reason,
    )
    return GenerateContentResponse(candidates=[cand])


@pytest.mark.asyncio
async def test_gemini_normal_completion_not_truncated():
    provider = GeminiProvider(api_key="test-key")
    provider.client = _FakeGeminiClient(response=_gemini_response(finish_reason="STOP"))
    provider.set_generation_model("gemini-2.5-flash")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.finish_reason == "STOP"
    assert result.truncated is False


@pytest.mark.asyncio
async def test_gemini_max_tokens_finish_reason_is_truncated():
    provider = GeminiProvider(api_key="test-key")
    provider.client = _FakeGeminiClient(
        response=_gemini_response(text='{"answer":"partial"', finish_reason="MAX_TOKENS")
    )
    provider.set_generation_model("gemini-2.5-flash")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.finish_reason == "MAX_TOKENS"
    assert result.truncated is True
    assert result.text == '{"answer":"partial"'


@pytest.mark.asyncio
async def test_gemini_missing_finish_reason_is_safe():
    from google.genai.types import GenerateContentResponse, Candidate, Content, Part

    cand = Candidate(content=Content(role="model", parts=[Part(text="hello")]), finish_reason=None)
    resp = GenerateContentResponse(candidates=[cand])
    provider = GeminiProvider(api_key="test-key")
    provider.client = _FakeGeminiClient(response=resp)
    provider.set_generation_model("gemini-2.5-flash")

    result = await provider.generate_text("prompt")

    assert result is not None
    assert result.text == "hello"
    assert result.finish_reason is None
    assert result.truncated is False
