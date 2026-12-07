# ======================================================
# Import Libs
# ======================================================

from enum import Enum


# ======================================================
# Func.
# ======================================================
# - LLMEnums — supported generation/embedding backends
# - OpenAIEnums — OpenAI-compatible message roles
# - CoHereEnums — Cohere roles and retrieval task types
# - GeminiEnums — Gemini user/model/system roles
# - DocumentTypeEnum — document vs query embedding types
# ======================================================

class LLMEnums(Enum):
    OPENAI = "OPENAI"
    COHERE = "COHERE"
    GEMINI = "GEMINI"
    NVIDIA = "NVIDIA"

class OpenAIEnums(Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"

class CoHereEnums(Enum):
    SYSTEM = "SYSTEM"
    USER = "USER"
    ASSISTANT = "CHATBOT"

    DOCUMENT = "search_document"
    QUERY = "search_query"


class GeminiEnums(Enum):
    # Only "user" and "model" are valid Content roles in the Gemini API.
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "model"



class DocumentTypeEnum(Enum):
    DOCUMENT = "document"
    QUERY = "query"