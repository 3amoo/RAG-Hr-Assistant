# ======================================================
# Import Libs
# ======================================================

import asyncio
import logging
from typing import List

from qdrant_client import QdrantClient, models

from models.db_schemes import RetrievedDocument

from ..VectorDBEnums import DistanceMethodEnums
from ..VectorDBInterface import VectorDBInterface


# ======================================================
# Func.
# ======================================================
# - QdrantDBProvider — Qdrant implementation of VectorDBInterface
#   - __init__ — initialize instance state and dependencies
#   - connect — open the vector store connection
#   - disconnect — close the vector store connection
#   - is_collection_existed — check whether a collection exists
#   - list_all_collections — list available collections
#   - get_collection_info — handle get collection info
#   - delete_collection — drop a collection
#   - create_collection — create a collection with the configured distance
#   - insert_one — insert a single vector record
#   - insert_many — bulk insert vector records
#   - search_by_vector — query the collection by vector similarity
# ======================================================

class QdrantDBProvider(VectorDBInterface):

    def __init__(self, db_client: str = None, default_vector_size: int = 786,
                 distance_method: str = None, index_threshold: int = 100,
                 url: str = None, api_key: str = None):

        self.client = None
        self.db_client = db_client
        self.url = url or None
        self.api_key = api_key or None
        self.distance_method = models.Distance.COSINE
        self.default_vector_size = default_vector_size
        self.index_threshold = index_threshold

        if distance_method == DistanceMethodEnums.DOT.value:
            self.distance_method = models.Distance.DOT

        self.logger = logging.getLogger("uvicorn")

    async def _call_sync(self, func, *args, **kwargs):
        """Run a blocking Qdrant client call without stalling the event loop."""
        return await asyncio.to_thread(func, *args, **kwargs)

    async def connect(self):
        if self.url:
            self.client = await self._call_sync(
                QdrantClient, url=self.url, api_key=self.api_key
            )
        else:
            self.client = await self._call_sync(QdrantClient, path=self.db_client)

    async def disconnect(self):
        if self.client is not None:
            await self._call_sync(self.client.close)
        self.client = None

    async def is_collection_existed(self, collection_name: str) -> bool:
        return await self._call_sync(
            self.client.collection_exists, collection_name=collection_name
        )

    async def list_all_collections(self) -> List:
        collections = await self._call_sync(self.client.get_collections)
        return collections.collections

    async def get_collection_info(self, collection_name: str, generation_id=None) -> dict:
        # generation_id is used by PGVector staging; Qdrant backend is inactive/minimal.
        if not await self.is_collection_existed(collection_name):
            return None
        return await self._call_sync(
            self.client.get_collection, collection_name=collection_name
        )


    async def delete_collection(self, collection_name: str):
        if await self.is_collection_existed(collection_name):
            self.logger.info("Deleting collection: %s", collection_name)
            return await self._call_sync(
                self.client.delete_collection, collection_name=collection_name
            )

        return False

    async def create_collection(self, collection_name: str,
                                embedding_size: int,
                                do_reset: bool = False):
        if do_reset:
            _ = await self.delete_collection(collection_name=collection_name)

        if not await self.is_collection_existed(collection_name):
            self.logger.info("Creating new Qdrant collection: %s", collection_name)
            _ = await self._call_sync(
                self.client.create_collection,
                collection_name=collection_name,
                vectors_config=models.VectorParams(
                    size=embedding_size,
                    distance=self.distance_method,
                ),
            )
            return True

        return False

    async def insert_one(self, collection_name: str, text: str, vector: list,
                         metadata: dict = None, record_id: str = None, 
                         generation_id=None):
        if not await self.is_collection_existed(collection_name):
            self.logger.error(
                "Can not insert new record to non-existed collection: %s",
                collection_name,
            )
            return False

        if record_id is None:
            self.logger.error("Can not insert a record without an id")
            return False

        try:
            _ = await self._call_sync(
                self.client.upsert,
                collection_name=collection_name,
                points=[
                    models.PointStruct(
                        id=record_id,
                        vector=vector,
                        payload={
                            "text": text,
                            "metadata": metadata or {},
                            "generation_id": str(generation_id) if generation_id is not None else None,
                        }
                    )
                ],
            )
        except Exception as e:
            self.logger.error("Error while inserting record: %s", e)
            return False

        return True

    async def insert_many(self, collection_name: str, texts: list,
                          vectors: list, metadata: list = None,
                          record_ids: list = None, batch_size: int = 50,
                          generation_id=None):
        if not await self.is_collection_existed(collection_name):
            self.logger.error(
                "Can not insert new records to non-existed collection: %s",
                collection_name,
            )
            return False

        if metadata is None:
            metadata = [None] * len(texts)

        if record_ids is None:
            record_ids = list(range(0, len(texts)))

        for i in range(0, len(texts), batch_size):
            batch_end = i + batch_size
            batch_texts = texts[i:batch_end]
            batch_vectors = vectors[i:batch_end]
            batch_metadata = metadata[i:batch_end]
            batch_record_ids = record_ids[i:batch_end]

            batch_records = [
                models.PointStruct(
                    id=batch_record_ids[x],
                    vector=batch_vectors[x],
                    payload={
                        "text": batch_texts[x],
                        "metadata": batch_metadata[x] or {},
                        "generation_id": str(generation_id) if generation_id is not None else None,
                    }
                )
                for x in range(len(batch_texts))
            ]

            try:
                _ = await self._call_sync(
                    self.client.upsert,
                    collection_name=collection_name,
                    points=batch_records,
                )
            except Exception as e:
                self.logger.error("Error while inserting batch: %s", e)
                return False

        return True

    async def search_by_vector(self, collection_name: str, vector: list,
                            limit: int = 5, generation_id=None):
        if not await self.is_collection_existed(collection_name):
            self.logger.error(
                "Can not search for records in a non-existed collection: %s",
                collection_name,
            )
            return None

        query_filter = None
        if generation_id is not None:
            query_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="generation_id",
                        match=models.MatchValue(value=str(generation_id)),
                    )
                ]
            )

        response = await self._call_sync(
            self.client.query_points,
            collection_name=collection_name,
            query=vector,
            limit=limit,
            query_filter=query_filter,
        )
        results = response.points

        if not results:
            return None

        documents = []
        for result in results:
            payload = result.payload or {}
            documents.append(
                RetrievedDocument(
                    score=result.score,
                    text=payload.get("text", ""),
                    chunk_id=result.id if isinstance(result.id, int) else None,
                    metadata=payload.get("metadata") or {},
                )
            )
        return documents


    async def delete_generation_vectors(self, collection_name: str, generation_id):
        if not await self.is_collection_existed(collection_name):
            return 0

        await self._call_sync(
            self.client.delete,
            collection_name=collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="generation_id",
                            match=models.MatchValue(value=str(generation_id)),
                        )
                    ]
                )
            ),
        )
        return 0 