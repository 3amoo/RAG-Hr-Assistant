# ======================================================
# Import Libs
# ======================================================

from ..LLMInterface import LLMInterface
from ..LLMEnums import OpenAIEnums
from openai import AsyncOpenAI
import logging
from typing import List, Union
from ..LLMModels import GenerationResult, normalize_finish_reason, is_truncated_finish_reason


# ======================================================
# Func.
# ======================================================
# - OpenAIProvider — OpenAI-compatible implementation of LLMInterface
#   - __init__ — initialize instance state and dependencies
#   - set_generation_model — select the generation model id
#   - set_embedding_model — select the embedding model and size
#   - process_text — truncate and trim text to configured limit
#   - generate_text — generate a grounded text response
#   - embed_text — embed one or more text inputs
#   - construct_prompt — build a provider-specific message dict
# ======================================================

class OpenAIProvider(LLMInterface):

    def __init__(self, api_key: str, api_url: str=None,
                       default_input_max_characters: int=1000,
                       default_generation_max_output_tokens: int=1000,
                       default_generation_temperature: float=0.1,
                       request_timeout_seconds: float=30.0):
        
        self.api_key = api_key
        self.api_url = api_url

        self.default_input_max_characters = default_input_max_characters
        self.default_generation_max_output_tokens = default_generation_max_output_tokens
        self.default_generation_temperature = default_generation_temperature
        self.request_timeout_seconds = request_timeout_seconds

        self.generation_model_id = None

        self.embedding_model_id = None
        self.embedding_size = None

        self.client = AsyncOpenAI(
            api_key = self.api_key,
            base_url = self.api_url if self.api_url and len(self.api_url) else None,
            timeout = self.request_timeout_seconds,
            max_retries = 1,
        )

        self.enums = OpenAIEnums
        self.logger = logging.getLogger(__name__)

    def set_generation_model(self, model_id: str):
        self.generation_model_id = model_id

    def set_embedding_model(self, model_id: str, embedding_size: int):
        self.embedding_model_id = model_id
        self.embedding_size = embedding_size

    def process_text(self, text: str):
        return text[:self.default_input_max_characters].strip()

    async def generate_text(self, prompt: str, chat_history: list=None, max_output_tokens: int=None,
                            temperature: float = None):
        
        if not self.client:
            self.logger.error("OpenAI client was not set")
            return None

        if not self.generation_model_id:
            self.logger.error("Generation model for OpenAI was not set")
            return None


        max_output_tokens = (
            max_output_tokens
            if max_output_tokens is not None
            else self.default_generation_max_output_tokens
        )
        temperature = (
            temperature
            if temperature is not None
            else self.default_generation_temperature
        )


        chat_history = list(chat_history or [])
        chat_history.append(
            self.construct_prompt(prompt=prompt, role=OpenAIEnums.USER.value)
        )

        try:
            response = await self.client.chat.completions.create(
                model = self.generation_model_id,
                messages = chat_history,
                max_tokens = max_output_tokens,
                temperature = temperature
            )
        except Exception:
            self.logger.exception("Error while generating text with OpenAI")
            return None

        if not response or not response.choices or len(response.choices) == 0 or not response.choices[0].message:
            self.logger.error("Error while generating text with OpenAI")
            return None

        choice = response.choices[0]
        finish_reason = normalize_finish_reason(choice.finish_reason)
        truncated = is_truncated_finish_reason(finish_reason)

        if truncated:
            self.logger.warning(
                "Generation stopped at the token limit (provider=OpenAI-compatible, "
                "model=%s, max_tokens=%s)",
                self.generation_model_id,
                max_output_tokens,
            )

        return GenerationResult(
            text=choice.message.content or "",
            finish_reason=finish_reason,
            truncated=truncated,
        )


    async def embed_text(self, text: Union[str, List[str]], document_type: str = None):
        
        if not self.client:
            self.logger.error("OpenAI client was not set")
            return None
        
        if isinstance(text, str):
            text = [text]

        if not self.embedding_model_id:
            self.logger.error("Embedding model for OpenAI was not set")
            return None
        
        request_kwargs = {
            "model": self.embedding_model_id,
            "input": text,
        }
        if self.embedding_size:
            request_kwargs["dimensions"] = self.embedding_size

        try:
            response = await self.client.embeddings.create(**request_kwargs)
        except Exception:
            self.logger.exception("Error while embedding text with OpenAI")
            return None

        if not response or not response.data or len(response.data) == 0 or not response.data[0].embedding:
            self.logger.error("Error while embedding text with OpenAI")
            return None

        return [ rec.embedding for rec in response.data ]

    def construct_prompt(self, prompt: str, role: str):
        return {
            "role": role,
            "content": prompt,
        }
    


    

