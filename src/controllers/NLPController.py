# ======================================================
# Import Libs
# ======================================================

import asyncio
import json
import logging
import re

from .BaseController import BaseController
from models.db_schemes import Project, DataChunk, RetrievedDocument
from models.RagModels import Citation, RagAnswer
from stores.llm.LLMEnums import DocumentTypeEnum
from stores.llm.templates.template_parser import TemplateParser
from utils.chunk_header import build_chunk_embedding_text
from utils.arabic import normalize_arabic_for_search
from utils.search_text import tokenize

# ======================================================
# Func.
# ======================================================
# - NLPController — orchestrate indexing, retrieval and RAG answers
#   - __init__ — initialize instance state and dependencies
#   - create_collection_name — build the size/project-specific collection name
#   - reset_vector_db_collection — delete and recreate a project collection
#   - get_vector_db_collection_info — return collection statistics or None
#   - index_into_vector_db — embed chunks and insert them into the vector store
#   - search_vector_db_collection — run vector similarity search for a query
#   - _build_citation — build a citation object from a retrieved chunk
#   - _detect_language — detect the prompt locale from the question text
#   - _refusal — return the standard low-confidence refusal
#   - answer_rag_question — retrieve evidence and generate a cited answer
# ======================================================

class NLPController(BaseController):

    def __init__(self, vectordb_client, generation_client,
                 embedding_client, template_parser):
        super().__init__()

        self.vectordb_client = vectordb_client
        self.generation_client = generation_client
        self.embedding_client = embedding_client
        self.template_parser = template_parser
        self.logger = logging.getLogger(__name__)

    async def _call_with_timeout(self, awaitable):
        """Bound a single upstream LLM call and report a timeout as no result."""
        timeout = self.app_settings.LLM_REQUEST_TIMEOUT_SECONDS
        try:
            return await asyncio.wait_for(awaitable, timeout=timeout)
        except asyncio.TimeoutError:
            self.logger.warning("LLM request timed out after %.1fs", timeout)
            return None

    def create_collection_name(self, project_id: str):
        return f"vectors_{self.vectordb_client.default_vector_size}_{project_id}".strip()

    async def reset_vector_db_collection(self, project: Project):
        collection_name = self.create_collection_name(project_id=project.project_id)
        return await self.vectordb_client.delete_collection(collection_name=collection_name)



    async def get_vector_db_collection_info(self, project: Project, generation_id=None):
        if not generation_id:
            return None
        collection_name = self.create_collection_name(project_id=project.project_id)
        collection_info = await self.vectordb_client.get_collection_info(
            collection_name=collection_name,
            generation_id=generation_id,
        )
        return json.loads(
            json.dumps(collection_info, default=lambda x: x.__dict__)
        )




    async def index_into_vector_db(self, project: Project, chunks: list[DataChunk],
                            chunks_ids: list[int],
                            do_reset: bool = False,
                            generation_id=None):

        if not generation_id:
            return False

        # step1: get collection name
        collection_name = self.create_collection_name(project_id=project.project_id)

        # Keep original text for storage and citation display.
        texts = [chunk.chunk_text for chunk in chunks]
        metadata = [chunk.chunk_metadata for chunk in chunks]

        # Headers and Arabic folding change the embedding input only.
        embedding_texts = list(texts)

        if self.app_settings.CHUNK_CONTEXT_HEADER:
            embedding_texts = [
                build_chunk_embedding_text(
                    text=chunk.chunk_text,
                    metadata=chunk.chunk_metadata,
                )
                for chunk in chunks
            ]

        if getattr(self.app_settings, "ARABIC_NORMALIZE_EMBEDDINGS", False):
            embedding_texts = [
                normalize_arabic_for_search(value) for value in embedding_texts
            ]

        vectors = await self._call_with_timeout(
            self.embedding_client.embed_text(
                text=embedding_texts,
                document_type=DocumentTypeEnum.DOCUMENT.value,
            )
        )

        if not vectors:
            return False

        # step3: create collection if not exists
        _ = await self.vectordb_client.create_collection(
            collection_name=collection_name,
            embedding_size=self.embedding_client.embedding_size,
            do_reset=do_reset,
        )

        # step4: insert into vector db
        inserted = await self.vectordb_client.insert_many(
            collection_name=collection_name,
            texts=texts,
            metadata=metadata,
            vectors=vectors,
            record_ids=chunks_ids,
            generation_id=generation_id,
        )
        return bool(inserted)


    async def search_vector_db_collection(
        self,
        project: Project,
        text: str,
        limit: int = 10,
        generation_id=None,
        department_id: int | None = None,
        language: str | None = None,
        doc_type: str | None = None,
        as_of: str | None = None,
    ):

        if not generation_id:
            return None
        if department_id is None:
            return None

        # step1: get collection name
        query_vector = None
        collection_name = self.create_collection_name(project_id=project.project_id)

        # step2: get text embedding vector (Arabic folding only for embedding input)
        embedding_text = (
            normalize_arabic_for_search(text)
            if getattr(self.app_settings, "ARABIC_NORMALIZE_EMBEDDINGS", False)
            else text
        )
        vectors = await self._call_with_timeout(
            self.embedding_client.embed_text(
                text=embedding_text,
                document_type=DocumentTypeEnum.QUERY.value,
            )
        )

        if not vectors or len(vectors) == 0:
            return None

        if isinstance(vectors, list) and len(vectors) > 0:
            query_vector = vectors[0]

        if not query_vector:
            return None

        # A reranker needs a wider candidate set than the final prompt window.
        rerank_enabled = bool(
            getattr(self.app_settings, "RERANK_ENABLED", False)
        )
        retrieval_limit = int(limit)
        if rerank_enabled:
            retrieval_limit = max(
                retrieval_limit,
                int(getattr(self.app_settings, "RERANK_CANDIDATE_LIMIT", limit)),
            )

        results = await self.vectordb_client.search_by_vector(
            collection_name=collection_name,
            vector=query_vector,
            limit=retrieval_limit,
            generation_id=generation_id,
            project_id=project.project_id,
            department_id=department_id,
            query_text=text,
            language=language,
            doc_type=doc_type,
            as_of=as_of,
        )

        results = results or []
        if rerank_enabled:
            results = self._rerank_documents(text, results)[:int(limit)]
        return results

    @classmethod
    def _rerank_terms(cls, text: str) -> set[str]:
        return tokenize(text)

    @classmethod
    def _rerank_documents(
        cls,
        query: str,
        documents: list[RetrievedDocument],
    ) -> list[RetrievedDocument]:
        """Reorder candidates with a local lexical relevance signal.

        This is deterministic and keeps documents in-process. It blends the
        normalised first-stage score with query-term overlap and an exact
        phrase bonus. The stored retrieval score is not changed.
        """
        if len(documents) < 2:
            return documents

        query_terms = cls._rerank_terms(query)
        if not query_terms:
            return documents

        scores = [float(document.score) for document in documents]
        low, high = min(scores), max(scores)
        span = high - low
        phrase = " ".join(query.lower().split())

        ranked = []
        for position, document in enumerate(documents):
            document_terms = cls._rerank_terms(document.text)
            overlap = len(query_terms & document_terms) / len(query_terms)
            phrase_bonus = (
                1.0 if phrase and phrase in document.text.lower() else 0.0
            )
            normalised_score = (
                (float(document.score) - low) / span if span > 0 else 1.0
            )
            blended = (
                0.4 * normalised_score
                + 0.5 * overlap
                + 0.1 * phrase_bonus
            )
            ranked.append((blended, -position, document))

        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in ranked]

    QUOTE_MAX_CHARS = 240

    FOLLOW_UP_PATTERNS = re.compile(
        r"\b(it|they|them|this|that|these|those|its|their|what about|and for|"
        r"does it|do they|how about|same for|what if)\b",
        re.IGNORECASE,
    )

    ARABIC_FOLLOW_UP_MARKERS = (
        "وماذا عن",
        "وماذا لو",
        "وهل",
        "هل يزيد",
        "هل تتغير",
        "له",
        "لها",
        "ذلك",
        "هذا",
        "هذه",
        "نفس الشيء",
        "وبالنسبة",
    )

    def _build_citation(self, document: RetrievedDocument) -> Citation:
        metadata = document.metadata or {}
        return Citation(
            chunk_id=document.chunk_id,
            asset_name=metadata.get("source"),
            doc_type=metadata.get("doc_type"),
            page=metadata.get("page"),
            section=metadata.get("section"),
            effective_date=metadata.get("effective_date"),
            language=metadata.get("language"),
            score=float(document.score),
            quote=document.text[: self.QUOTE_MAX_CHARS],
            also_in=metadata.get("also_in"),
        )

    @staticmethod
    def _collapse_duplicate_hits(
        documents: list[RetrievedDocument],
    ) -> list[RetrievedDocument]:
        """Keep one hit per chunk hash and record the alternate sources."""
        groups: dict[str, list[RetrievedDocument]] = {}

        for document in documents:
            chunk_hash = (document.metadata or {}).get("chunk_hash")
            if chunk_hash:
                chunk_hash = str(chunk_hash).strip().lower()
            key = chunk_hash or f"chunk:{document.chunk_id}"
            groups.setdefault(key, []).append(document)

        collapsed: list[RetrievedDocument] = []

        for items in groups.values():
            items.sort(key=lambda item: float(item.score), reverse=True)
            primary = items[0]
            alternatives = [
                {
                    "chunk_id": item.chunk_id,
                    "source": (item.metadata or {}).get("source"),
                    "page": (item.metadata or {}).get("page"),
                    "section": (item.metadata or {}).get("section"),
                }
                for item in items[1:]
            ]

            if alternatives:
                primary = primary.model_copy(
                    update={
                        "metadata": {
                            **(primary.metadata or {}),
                            "also_in": alternatives,
                        }
                    }
                )

            collapsed.append(primary)

        return sorted(
            collapsed,
            key=lambda item: float(item.score),
            reverse=True,
        )

    @staticmethod
    def _detect_language(query: str) -> str:
        """Select the prompt locale from the question, not retrieved documents."""
        return "ar" if re.search(r"[\u0600-\u06FF]", query) else "en"

    def _refusal(
        self,
        template_parser: TemplateParser = None,
        reason: str = "insufficient_evidence",
    ) -> RagAnswer:
        parser = template_parser or self.template_parser
        return RagAnswer(
            answer=parser.get("rag", "refusal_message"),
            citations=[],
            low_confidence=True,
            confidence_reason=reason,
            answer_status="refused",
        )

    def _upstream_error(self, message: str) -> RagAnswer:
        return RagAnswer(
            answer="",
            citations=[],
            low_confidence=None,
            confidence_reason=None,
            upstream_error=message,
        )

    REFUSAL_PHRASES = (
        "لم ترد هذه المعلومة في المستندات المقدمة",
        "The provided documents do not state this",
        "لا تتوفر معلومات كافية في المستندات المفهرسة للإجابة عن هذا السؤال",
        "The available documents do not contain sufficient information to answer this question",
    )
    LIMITED_MIN_CHARS = 25

    @classmethod
    def _answer_status(cls, answer_text: str, refusal: bool, citation_count: int) -> str:
        """Display state only. It never changes low_confidence or refusal metrics."""
        if not refusal:
            return "answered"
        if citation_count == 0:
            return "refused"

        remainder = answer_text or ""
        for phrase in cls.REFUSAL_PHRASES:
            remainder = remainder.replace(phrase, " ")
        remainder = re.sub(r"[\W_]+", "", remainder)

        return "limited" if len(remainder) >= cls.LIMITED_MIN_CHARS else "refused"

    def _needs_query_rewrite(self, query: str, history: list[dict] | None) -> bool:
        if not history:
            return False
        if self.FOLLOW_UP_PATTERNS.search(query):
            return True
        normalized = query.strip()
        return any(marker in normalized for marker in self.ARABIC_FOLLOW_UP_MARKERS)

    async def _rewrite_follow_up_query(
        self,
        query: str,
        history: list[dict] | None,
    ) -> str:
        if not self._needs_query_rewrite(query, history):
            return query

        recent = (history or [])[-6:]
        conversation_text = "\n".join(
            f"{item.get('role', 'user')}: {str(item.get('content', ''))[:700]}"
            for item in recent
            if str(item.get("content", "")).strip()
        )

        prompt = "\n".join([
            "Rewrite the current follow-up as one standalone search question.",
            "Use the conversation only to resolve references such as it, they, this, or that.",
            "Do not answer the question.",
            "Do not add facts that are not present in the conversation.",
            "Return only the rewritten question, with no label or explanation.",
            "",
            "## Recent conversation",
            conversation_text,
            "",
            "## Current question",
            query,
        ])

        response = await self._call_with_timeout(
            self.generation_client.generate_text(
                prompt=prompt,
                chat_history=[],
            )
        )

        if response is None or response.truncated or not response.text.strip():
            self.logger.warning("Follow-up query rewrite failed; using original question")
            return query

        rewritten = response.text.strip().strip('"')
        if len(rewritten) > 1000 or "\n" in rewritten:
            self.logger.warning("Follow-up rewrite was not a single short question")
            return query

        return rewritten

    async def answer_rag_question(
        self,
        project: Project,
        query: str,
        limit: int = 10,
        generation_id=None,
        department_id: int | None = None,
        conversation_history: list[dict] | None = None,
        retrieved_documents: list[RetrievedDocument] | None = None,
        language: str | None = None,
        doc_type: str | None = None,
        as_of: str | None = None,
    ):

        if not generation_id:
            return self._upstream_error("missing_generation_id")
        if department_id is None:
            return self._upstream_error("missing_department_id")

        # Build a request-local parser so concurrent questions in different
        # languages cannot change each other's prompt locale.
        request_parser = TemplateParser(
            language=self._detect_language(query),
            default_language=self.template_parser.default_language,
        )

        # Use supplied documents during evaluation.
        # Normal API requests continue to retrieve documents internally.
        if retrieved_documents is None:
            retrieval_query = await self._rewrite_follow_up_query(
                query=query,
                history=conversation_history,
            )

            retrieved_documents = await self.search_vector_db_collection(
                project=project,
                text=retrieval_query,
                limit=limit,
                generation_id=generation_id,
                department_id=department_id,
                language=language,
                doc_type=doc_type,
                as_of=as_of,
            )

            if retrieved_documents is None:
                return self._upstream_error("embedding_failed")

        if not retrieved_documents:
            return self._refusal(request_parser)

        # Only documents above the configured threshold may enter the prompt.
        threshold = self.app_settings.MIN_RETRIEVAL_SCORE
        relevant_documents = [
            doc for doc in retrieved_documents
            if doc.chunk_id is not None and float(doc.score) >= threshold
        ]

        # Keep the first (highest-scoring) copy of each chunk.
        unique_documents = []
        seen_chunk_ids = set()
        for document in relevant_documents:
            if document.chunk_id in seen_chunk_ids:
                continue
            seen_chunk_ids.add(document.chunk_id)
            unique_documents.append(document)
        relevant_documents = unique_documents

        # Identical text from different assets must occupy one prompt slot only.
        relevant_documents = self._collapse_duplicate_hits(relevant_documents)

        if not relevant_documents:
            return self._refusal(request_parser, reason="retrieval_below_threshold")
        system_prompt = request_parser.get("rag", "system_prompt")
        documents_prompts = "\n".join(
            request_parser.get(
                "rag",
                "document_prompt",
                {
                    "doc_num": index + 1,
                    "chunk_id": document.chunk_id,
                    "chunk_text": self.generation_client.process_text(document.text),
                },
            )
            for index, document in enumerate(relevant_documents)
        )
        footer_prompt = request_parser.get("rag", "footer_prompt", {"query": query})
        chat_history = [
            self.generation_client.construct_prompt(
                prompt=system_prompt,
                role=self.generation_client.enums.SYSTEM.value,
            )
        ]


        for message in (conversation_history or [])[-6:]:
            role = message.get("role")
            if role not in ("user", "assistant"):
                continue
            content = str(message.get("content", ""))[:1000]
            if content:
                chat_history.append(
                    self.generation_client.construct_prompt(
                        prompt=content,
                        role=role,
                    )
                )

        full_prompt = "\n\n".join([documents_prompts, footer_prompt])

        generation_result = await self._call_with_timeout(
            self.generation_client.generate_text(
                prompt=full_prompt,
                chat_history=chat_history,
            )
        )

        if generation_result is None:
            return self._upstream_error("generation_failed")
        if generation_result.truncated:
            return self._refusal(request_parser, reason="generation_truncated")

        answer_text, selected_documents, model_refusal, parse_error = (
            self._parse_grounded_response(
                generation_result.text,
                relevant_documents,
            )
        )

        if parse_error:
            self.logger.warning("Refusing invalid generated response: %s", parse_error)
            return self._refusal(request_parser, reason=parse_error)

        return RagAnswer(
            answer=answer_text,
            citations=[self._build_citation(doc) for doc in selected_documents],
            answer_status=self._answer_status(
                answer_text, bool(model_refusal), len(selected_documents)
            ),
            low_confidence=model_refusal,
            confidence_reason=(
                "model_refusal"
                if model_refusal
                else "retrieval_threshold_and_citation_ids_valid"
            ),
        )



    async def delete_generation_vectors(self, project: Project, generation_id):
        collection_name = self.create_collection_name(project_id=project.project_id)
        return await self.vectordb_client.delete_generation_vectors(
            collection_name=collection_name,
            generation_id=generation_id,
        )

    @staticmethod
    def _parse_grounded_response(
        raw_text: str,
        documents: list[RetrievedDocument],
    ):
        """Return (answer, selected_documents, refusal, error_reason).

        Citation IDs must be integers belonging to the retrieved context.
        A refusal may have supporting citations or an empty citation list.
        A non-refusal must contain at least one valid citation.
        """
        if not isinstance(raw_text, str) or not raw_text.strip():
            return None, [], None, "empty_generation"

        try:
            payload = json.loads(raw_text)
        except (json.JSONDecodeError, TypeError):
            return None, [], None, "invalid_json"

        if not isinstance(payload, dict):
            return None, [], None, "invalid_json_object"

        answer_text = payload.get("answer")
        requested_ids = payload.get("citation_chunk_ids")
        model_refusal = payload.get("refusal")

        if not isinstance(answer_text, str) or not answer_text.strip():
            return None, [], None, "empty_answer"

        if not isinstance(model_refusal, bool):
            return None, [], None, "invalid_refusal_flag"

        if not isinstance(requested_ids, list):
            return None, [], None, "no_selected_citations"

        if not requested_ids and not model_refusal:
            return None, [], None, "no_selected_citations"

        retrieved_by_id = {
            doc.chunk_id: doc
            for doc in documents
            if isinstance(doc.chunk_id, int)
            and not isinstance(doc.chunk_id, bool)
        }

        selected = []
        seen_ids = set()

        for chunk_id in requested_ids:
            if isinstance(chunk_id, bool) or not isinstance(chunk_id, int):
                return None, [], None, "invalid_citation_id_type"

            if chunk_id not in retrieved_by_id:
                return None, [], None, "citation_id_not_in_retrieved_context"

            if chunk_id not in seen_ids:
                selected.append(retrieved_by_id[chunk_id])
                seen_ids.add(chunk_id)

        return answer_text.strip(), selected, model_refusal, None
