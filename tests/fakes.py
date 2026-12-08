from models.db_schemes import RetrievedDocument
from stores.llm.LLMModels import GenerationResult


class FakeEnums:
    SYSTEM = type("SystemRole", (), {"value": "system"})()


class FakeGeneration:
    enums = FakeEnums()

    def __init__(self, answer="Here is the answer.", *, finish_reason="STOP", truncated=False):
        if isinstance(answer, GenerationResult):
            self.result = answer
        else:
            self.result = GenerationResult(
                text=answer,
                finish_reason=finish_reason,
                truncated=truncated,
            )

    def process_text(self, text):
        return text

    def construct_prompt(self, prompt, role):
        return {"role": role, "content": prompt}

    async def generate_text(self, prompt, chat_history=None):
        return self.result


class FakeEmbedding:
    embedding_size = 1024

    async def embed_text(self, text, document_type=None):
        return [[0.1] * self.embedding_size]


class FakeVectorDB:
    default_vector_size = 1024

    def __init__(self, documents):
        self.documents = documents
        self.search_calls = []

    async def search_by_vector(
        self,
        collection_name,
        vector,
        limit,
        generation_id=None,
        project_id=None,
        department_id=None,
        query_text=None,
        language=None,
        doc_type=None,
        as_of=None,
    ):
        self.search_calls.append(
            {
                "collection_name": collection_name,
                "vector": vector,
                "limit": limit,
                "generation_id": generation_id,
                "project_id": project_id,
                "department_id": department_id,
                "query_text": query_text,
                "language": language,
                "doc_type": doc_type,
                "as_of": as_of,
            }
        )
        return self.documents[:limit]

    async def delete_generation_vectors(self, collection_name: str, generation_id):
        return 0


class FakeProject:
    project_id = 1


def document(text, score, chunk_id=1, metadata=None):
    return RetrievedDocument(
        text=text,
        score=score,
        chunk_id=chunk_id,
        metadata=metadata or {},
    )
