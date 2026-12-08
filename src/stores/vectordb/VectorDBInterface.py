# ======================================================
# Import Libs
# ======================================================

from abc import ABC, abstractmethod
from typing import List
from models.db_schemes import RetrievedDocument


# ======================================================
# Func.
# ======================================================
# - VectorDBInterface — abstract contract for vector stores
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

class VectorDBInterface(ABC):

    @abstractmethod
    def connect(self):
        pass

    @abstractmethod
    def disconnect(self):
        pass

    @abstractmethod
    def is_collection_existed(self, collection_name: str) -> bool:
        pass

    @abstractmethod
    def list_all_collections(self) -> List:
        pass

    @abstractmethod
    async def get_collection_info(self, collection_name: str, generation_id=None) -> dict:
        pass

    @abstractmethod
    def delete_collection(self, collection_name: str):
        pass

    @abstractmethod
    async def create_collection(self, collection_name: str,
                                embedding_size: int,
                                do_reset: bool = False):
        pass

    @abstractmethod
    async def insert_one(self, collection_name: str, text: str, vector: list,
                        metadata: dict = None,
                        record_id: str = None,
                        generation_id = None):
        pass

    @abstractmethod
    async def insert_many(self, collection_name: str, texts: list,
                        vectors: list, metadata: list = None,
                        record_ids: list = None, batch_size: int = 50,
                        generation_id = None):
        pass

    @abstractmethod
    async def search_by_vector(
        self,
        collection_name: str,
        vector: list,
        limit: int,
        generation_id=None,
        project_id: int | None = None,
        department_id: int | None = None,
        query_text: str | None = None,
        language: str | None = None,
        doc_type: str | None = None,
        as_of: str | None = None,
    ):
        raise NotImplementedError

    @abstractmethod
    async def delete_generation_vectors(self, collection_name: str, generation_id):
        pass
