# ======================================================
# Import Libs
# ======================================================


from .LLMEnums import LLMEnums
from .providers import (
    OpenAIProvider,
    CoHereProvider,
    GeminiProvider,
    NvidiaProvider,
)

# ======================================================
# Func.
# ======================================================
# - LLMProviderFactory — instantiate the configured LLM provider
#   - __init__ — initialize instance state and dependencies
#   - create — build a provider instance from settings
# ======================================================

class LLMProviderFactory:
    def __init__(self, config: dict):
        self.config = config

    def create(self, provider: str):
        if provider == LLMEnums.OPENAI.value:
            return OpenAIProvider(
                api_key = self.config.OPENAI_API_KEY,
                api_url = self.config.OPENAI_API_URL,
                default_input_max_characters=self.config.INPUT_DAFAULT_MAX_CHARACTERS,
                default_generation_max_output_tokens=self.config.GENERATION_DAFAULT_MAX_TOKENS,
                default_generation_temperature=self.config.GENERATION_DAFAULT_TEMPERATURE,
                request_timeout_seconds=getattr(
                    self.config, "LLM_REQUEST_TIMEOUT_SECONDS", 30.0
                ),
            )

        if provider == LLMEnums.COHERE.value:
            return CoHereProvider(
                api_key = self.config.COHERE_API_KEY,
                default_input_max_characters=self.config.INPUT_DAFAULT_MAX_CHARACTERS,
                default_generation_max_output_tokens=self.config.GENERATION_DAFAULT_MAX_TOKENS,
                default_generation_temperature=self.config.GENERATION_DAFAULT_TEMPERATURE,
                request_timeout_seconds=getattr(
                    self.config, "LLM_REQUEST_TIMEOUT_SECONDS", 30.0
                ),
            )

        if provider == LLMEnums.GEMINI.value:
            return GeminiProvider(
                api_key = self.config.GEMINI_API_KEY,
                default_input_max_characters=self.config.INPUT_DAFAULT_MAX_CHARACTERS,
                default_generation_max_output_tokens=self.config.GENERATION_DAFAULT_MAX_TOKENS,
                default_generation_temperature=self.config.GENERATION_DAFAULT_TEMPERATURE,
                request_timeout_ms=int(
                    getattr(self.config, "LLM_REQUEST_TIMEOUT_SECONDS", 30.0) * 1000
                ),
            )

        if provider == LLMEnums.NVIDIA.value:
            return NvidiaProvider(
                api_key=self.config.NVIDIA_API_KEY,
                api_url=self.config.NVIDIA_BASE_URL,
                default_input_max_characters=self.config.INPUT_DAFAULT_MAX_CHARACTERS,
                default_generation_max_output_tokens=self.config.GENERATION_DAFAULT_MAX_TOKENS,
                default_generation_temperature=self.config.GENERATION_DAFAULT_TEMPERATURE,
                request_timeout_seconds=getattr(
                    self.config, "LLM_REQUEST_TIMEOUT_SECONDS", 30.0
                ),
            )

        raise ValueError(
            f"Unsupported LLM backend {provider!r}; "
            f"supported: {[item.value for item in LLMEnums]}"
        )
