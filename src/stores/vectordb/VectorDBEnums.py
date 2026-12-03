# ======================================================
# Import Libs
# ======================================================

from enum import Enum


# ======================================================
# Func.
# ======================================================
# - VectorDBEnums — supported vector database backends
# - DistanceMethodEnums — supported distance metrics
# - PgVectorTableSchemeEnums — pgvector collection/table naming values
# - PgVectorDistanceMethodEnums — pgvector operator classes
# - PgVectorIndexTypeEnums — pgvector index types
# ======================================================

class VectorDBEnums(Enum):
    QDRANT = "QDRANT"
    PGVECTOR = "PGVECTOR"

class DistanceMethodEnums(Enum):
    COSINE = "cosine"
    DOT = "dot"

class PgVectorTableSchemeEnums(Enum):
    ID = 'id'
    TEXT = 'text'
    VECTOR = 'vector'
    CHUNK_ID = 'chunk_id'
    METADATA = 'metadata'
    GENERATION_ID = 'generation_id'
    _PREFIX = 'vectors_'

class PgVectorDistanceMethodEnums(Enum):
    COSINE = "vector_cosine_ops"
    DOT = "vector_ip_ops"

class PgVectorIndexTypeEnums(Enum):
    HNSW = "hnsw"
    IVFFLAT = "ivfflat"
