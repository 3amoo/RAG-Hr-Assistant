# ======================================================
# Import Libs
# ======================================================

import logging
from typing import List, Union

import cohere
from cohere.types.message import ChatbotMessage, SystemMessage, UserMessage
from ..LLMModels import GenerationResult, normalize_finish_reason, is_truncated_finish_reason
from ..LLMEnums import CoHereEnums, DocumentTypeEnum
from ..LLMInterface import LLMInterface


# ======================================================
# Func.
# ======================================================
# - CoHereProvider — Cohere implementation of LLMInterface
#   - __init__ — initialize instance state and dependencies
#   - set_generation_model — select the generation model id
#   - set_embedding_model — select the embedding model and size
#   - process_text — truncate and trim text to configured limit
#   - generate_text — generate a grounded text response
#   - embed_text — embed one or more text inputs
#   - construct_prompt — build a provider-specific message dict
# ======================================================

logger = logging.getLogger(__name__)


class CoHereProvider(LLMInterface):

    def __init__(self, api_key: str,
                 default_input_max_characters: int = 1000,
                 default_generation_max_output_tokens: int = 1000,
                 default_generation_temperature: float = 0.1,
                 request_timeout_seconds: float = 30.0):

        self.api_key = api_key
        self.request_timeout_seconds = request_timeout_seconds

        self.default_input_max_characters = default_input_max_characters
        self.default_generation_max_output_tokens = default_generation_max_output_tokens
        self.default_generation_temperature = default_generation_temperature

        self.generation_model_id = None

        self.embedding_model_id = None
        self.embedding_size = None

        self.client = cohere.AsyncClient(
            api_key=self.api_key,
            timeout=self.request_timeout_seconds,
            max_retries=1,
        )

        self.enums = CoHereEnums
        self.logger = logger

    def set_generation_model(self, model_id: str):
        self.generation_model_id = model_id

    def set_embedding_model(self, model_id: str, embedding_size: int):
        self.embedding_model_id = model_id
        self.embedding_size = embedding_size

    def process_text(self, text: str):
        return text[:self.default_input_max_characters].strip()

    async def generate_text(self, prompt: str, chat_history: list = None,
                      max_output_tokens: int = None, temperature: float = None):

        if not self.client:
            self.logger.error("CoHere client was not set")
            return None

        if not self.generation_model_id:
            self.logger.error("Generation model for CoHere was not set")
            return None

        max_output_tokens = (
            max_output_tokens or self.default_generation_max_output_tokens
        )
        temperature = temperature if temperature is not None else self.default_generation_temperature

        preamble = None
        history = []

        for message in chat_history or []:
            role = str(message.get("role", "USER")).upper()
            content = (
                message.get("text")
                or message.get("content")
                or message.get("message")
                or ""
            )

            if role == CoHereEnums.SYSTEM.value:
                preamble = content
            elif role in (CoHereEnums.USER.value, "USER"):
                history.append(UserMessage(message=content))
            else:
                history.append(ChatbotMessage(message=content))

        try:
            response = await self.client.chat(
                model=self.generation_model_id,
                message=self.process_text(prompt),
                preamble=preamble,
                chat_history=history or None,
                temperature=temperature,
                max_tokens=max_output_tokens,
            )
        except Exception:
            self.logger.exception("Error while generating text with CoHere")
            return None


        if not response:
            self.logger.error("Error while generating text with Cohere")
            return None

        finish_reason = getattr(response, "finish_reason", None)
        if finish_reason is None:
            meta = getattr(response, "meta", None)
            finish_reason = getattr(meta, "finish_reason", None) if meta else None

        finish_reason = normalize_finish_reason(finish_reason)
        truncated = is_truncated_finish_reason(finish_reason)
        text = getattr(response, "text", None) or ""

        if truncated:
            self.logger.warning(
                "Cohere generation reached its output limit (model=%s, max_tokens=%s)",
                self.generation_model_id,
                max_output_tokens,
            )

        if not text and not truncated:
            self.logger.error("Cohere returned no text")
            return None

        return GenerationResult(
            text=text,
            finish_reason=finish_reason,
            truncated=truncated,
        )

    async def embed_text(self, text: Union[str, List[str]], document_type: str = None):
        if not self.client:
            self.logger.error("CoHere client was not set")
            return None

        if isinstance(text, str):
            text = [text]

        if not self.embedding_model_id:
            self.logger.error("Embedding model for CoHere was not set")
            return None

        input_type = CoHereEnums.DOCUMENT.value
        if document_type == DocumentTypeEnum.QUERY.value:
            input_type = CoHereEnums.QUERY.value

        try:
            response = await self.client.embed(
                model=self.embedding_model_id,
                texts=[self.process_text(t) for t in text],
                input_type=input_type,
                embedding_types=["float"],
            )
        except Exception:
            self.logger.exception("Error while embedding text with CoHere")
            return None

        if not response or not response.embeddings:
            self.logger.error("Error while embedding text with CoHere")
            return None

        embeddings = response.embeddings
        floats = getattr(embeddings, "float_", None)
        if floats is None:
            floats = getattr(embeddings, "float", None)
        if floats is None:
            floats = embeddings

        vectors = [embedding for embedding in floats]
        if self.embedding_size is not None and any(
            len(vector) != self.embedding_size for vector in vectors
        ):
            self.logger.error(
                "CoHere returned embedding size %s, expected %s",
                [len(vector) for vector in vectors],
                self.embedding_size,
            )
            return None

        return vectors

    def construct_prompt(self, prompt: str, role: str):
        return {
            "role": role,
            "text": prompt,
        }
