
from typing import List, Union

from ..LLMModels import (
    GenerationResult,
    normalize_finish_reason,
    is_truncated_finish_reason,
)
from .OpenAIProvider import OpenAIProvider
from ..LLMEnums import DocumentTypeEnum


class NvidiaProvider(OpenAIProvider):
    """NVIDIA hosted API provider using its OpenAI-compatible interface."""

    async def generate_text(
        self,
        prompt: str,
        chat_history: list = None,
        max_output_tokens: int = None,
        temperature: float = None,
    ):
        if not self.client:
            self.logger.error("NVIDIA client was not set")
            return None

        if not self.generation_model_id:
            self.logger.error("Generation model for NVIDIA was not set")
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

        messages = list(chat_history or [])
        messages.append(
            self.construct_prompt(
                prompt=prompt,
                role=self.enums.USER.value,
            )
        )

        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "grounded_rag_response",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "answer": {"type": "string"},
                        "citation_chunk_ids": {
                            "type": "array",
                            "items": {"type": "integer"},
                        },
                        "refusal": {"type": "boolean"},
                    },
                    "required": [
                        "answer",
                        "citation_chunk_ids",
                        "refusal",
                    ],
                    "additionalProperties": False,
                },
            },
        }

        try:
            response = await self.client.chat.completions.create(
                model=self.generation_model_id,
                messages=messages,
                max_tokens=max_output_tokens,
                temperature=temperature,
                stream=False,
                response_format=response_format,
                extra_body={"reasoning_effort": "none"},
            )
        except Exception:
            self.logger.exception("Error while generating text with NVIDIA")
            return None

        if not response or not response.choices:
            self.logger.error("NVIDIA returned an invalid generation response")
            return None

        choice = response.choices[0]
        finish_reason = normalize_finish_reason(choice.finish_reason)
        truncated = is_truncated_finish_reason(finish_reason)
        text = choice.message.content or ""

        if not text and not truncated:
            self.logger.error("NVIDIA returned no generation text")
            return None

        return GenerationResult(
            text=text,
            finish_reason=finish_reason,
            truncated=truncated,
        )


    async def embed_text(
        self,
        text: Union[str, List[str]],
        document_type: str = None,
    ):
        if not self.client:
            self.logger.error("NVIDIA client was not set")
            return None

        if isinstance(text, str):
            text = [text]

        if not self.embedding_model_id:
            self.logger.error("Embedding model for NVIDIA was not set")
            return None

        input_type = (
            "query"
            if document_type == DocumentTypeEnum.QUERY.value
            else "passage"
        )

        request_kwargs = {
            "model": self.embedding_model_id,
            "input": text,
            "extra_body": {
                "input_type": input_type,
            },
        }

        if self.embedding_size:
            request_kwargs["dimensions"] = self.embedding_size

        try:
            response = await self.client.embeddings.create(**request_kwargs)
        except Exception:
            self.logger.exception("Error while embedding text with NVIDIA")
            return None

        if (
            not response
            or not response.data
            or len(response.data) != len(text)
        ):
            self.logger.error("NVIDIA returned an invalid embedding response")
            return None

        vectors = [record.embedding for record in response.data]

        if self.embedding_size is not None and any(
            len(vector) != self.embedding_size for vector in vectors
        ):
            self.logger.error(
                "NVIDIA returned embedding size %s, expected %s",
                [len(vector) for vector in vectors],
                self.embedding_size,
            )
            return None

        return vectors
