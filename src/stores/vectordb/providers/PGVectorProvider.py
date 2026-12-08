# ======================================================
# Import Libs
# ======================================================

from ..VectorDBInterface import VectorDBInterface
from ..VectorDBEnums import (DistanceMethodEnums, PgVectorTableSchemeEnums,
                             PgVectorDistanceMethodEnums, PgVectorIndexTypeEnums)
import logging
from typing import List
from models.db_schemes import RetrievedDocument
from sqlalchemy.sql import text as sql_text
from utils.search_text import build_keyword_query
import json


# ======================================================
# Func.
# ======================================================
# - _parse_metadata — decode JSONB metadata into a dict
# - PGVectorProvider — PostgreSQL + pgvector implementation
#   - __init__ — initialize instance state and dependencies
#   - connect — open the vector store connection
#   - disconnect — close the vector store connection
#   - is_collection_existed — check whether a collection exists
#   - list_all_collections — list available collections
#   - get_collection_info — handle get collection info
#   - delete_collection — drop a collection
#   - create_collection — create a collection with the configured distance
#   - ensure_keyword_index — add the keyword column/index idempotently
#   - is_index_existed — check whether a vector index exists
#   - create_vector_index — create an index once threshold is reached
#   - reset_vector_index — rebuild the vector index
#   - insert_one — insert a single vector record
#   - insert_many — bulk insert vector records
#   - search_by_vector — query the collection by vector similarity
# ======================================================

def _parse_metadata(value) -> dict:
    """Metadata is stored as JSONB but may come back as a JSON string."""
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return {}
    return {}

def _quote_ident(name: str) -> str:
    """Quote a SQL identifier, escaping embedded double quotes."""
    if not isinstance(name, str) or not name:
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return '"' + name.replace('"', '""') + '"'


class PGVectorProvider(VectorDBInterface):

    def __init__(
        self,
        db_client,
        default_vector_size: int = 786,
        distance_method: str = None,
        index_threshold: int = 100,
        hnsw_ef_search: int = 40,
        hybrid_search_enabled: bool = False,
        hybrid_candidate_limit: int = 30,
        rrf_k: int = 60,
    ):
        self.db_client = db_client
        self.default_vector_size = default_vector_size

        self.index_threshold = index_threshold
        self.hybrid_search_enabled = bool(hybrid_search_enabled)
        self.hybrid_candidate_limit = int(hybrid_candidate_limit)
        self.rrf_k = int(rrf_k)
        if self.hybrid_candidate_limit < 1:
            raise ValueError("hybrid_candidate_limit must be positive")
        if self.rrf_k < 1:
            raise ValueError("rrf_k must be positive")
        self.hnsw_ef_search = int(hnsw_ef_search)
        if not 1 <= self.hnsw_ef_search <= 1000:
            raise ValueError("hnsw_ef_search must be between 1 and 1000")

        if distance_method == DistanceMethodEnums.COSINE.value:
            distance_method = PgVectorDistanceMethodEnums.COSINE.value
        elif distance_method == DistanceMethodEnums.DOT.value:
            distance_method = PgVectorDistanceMethodEnums.DOT.value

        allowed_distance = {item.value for item in PgVectorDistanceMethodEnums}
        if distance_method is not None and distance_method not in allowed_distance:
            raise ValueError(
                f"Unsupported pgvector distance method {distance_method!r}; "
                f"supported: {sorted(allowed_distance)}"
            )
        self.pgvector_table_prefix = PgVectorTableSchemeEnums._PREFIX.value
        self.distance_method = distance_method

        self.logger = logging.getLogger("uvicorn")
        self.default_index_name = lambda collection_name: f"{collection_name}_vector_idx"


    async def connect(self):
        async with self.db_client() as session:
            try:
                await session.execute(
                    sql_text("CREATE EXTENSION IF NOT EXISTS vector")
                )
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def disconnect(self):
        pass

    async def is_collection_existed(self, collection_name: str) -> bool:

        record = None
        async with self.db_client() as session:
            async with session.begin():
                list_tbl = sql_text(
                    'SELECT 1 FROM pg_tables '
                    'WHERE tablename = :collection_name '
                    'AND schemaname = current_schema()'
                )
                results = await session.execute(list_tbl, {"collection_name": collection_name})
                record = results.scalar_one_or_none()

        return record

    async def list_all_collections(self) -> List:
        records = []
        async with self.db_client() as session:
            async with session.begin():
                list_tbl = sql_text(
                    'SELECT tablename FROM pg_tables '
                    'WHERE tablename LIKE :prefix '
                    'AND schemaname = current_schema()'
                )
                results = await session.execute(list_tbl, {"prefix": f"{self.pgvector_table_prefix}%"})
                records = results.scalars().all()

        return records

    async def get_collection_info(self, collection_name: str, generation_id=None) -> dict:
        async with self.db_client() as session:
            async with session.begin():

                table_info_sql = sql_text(f'''
                    SELECT schemaname, tablename, tableowner, tablespace, hasindexes
                    FROM pg_tables
                    WHERE tablename = :collection_name
                    AND schemaname = current_schema()
                ''')

                table_info = await session.execute(table_info_sql, {"collection_name": collection_name})
                table_data = table_info.fetchone()
                if not table_data:
                    # The collection has not been indexed yet. Counting rows in
                    # a missing table raises UndefinedTableError, so stop here.
                    return None

                where_clause = ""
                params = {}
                if generation_id is not None:
                    where_clause = " WHERE generation_id = :generation_id"
                    params["generation_id"] = str(generation_id)

                count_sql = sql_text(f'SELECT COUNT(*) FROM {_quote_ident(collection_name)}{where_clause}')
                record_count = await session.execute(count_sql, params)

                return {
                    "table_info": {
                        "schemaname": table_data[0],
                        "tablename": table_data[1],
                        "tableowner": table_data[2],
                        "tablespace": table_data[3],
                        "hasindexes": table_data[4],
                    },
                    "record_count": record_count.scalar_one(),
                }

    async def delete_collection(self, collection_name: str):
        async with self.db_client() as session:
            async with session.begin():
                self.logger.info(f"Deleting collection: {collection_name}")

                delete_sql = sql_text(f'DROP TABLE IF EXISTS {_quote_ident(collection_name)}')
                await session.execute(delete_sql)
                await session.commit()

        return True

    async def create_collection(self, collection_name: str,
                                      embedding_size: int,
                                      do_reset: bool = False):

        table = _quote_ident(collection_name)
        unique_idx = _quote_ident(f"uq_{collection_name}_generation_chunk")
        gen_idx = _quote_ident(f"ix_{collection_name}_generation_id")
        keyword_idx = _quote_ident(f"ix_{collection_name}_text_search")

        async with self.db_client() as session:
            async with session.begin():
                await session.execute(
                    sql_text("SELECT pg_advisory_xact_lock(hashtext(:lock_name))"),
                    {"lock_name": f"collection:{collection_name}"},
                )
                exists = await session.execute(
                    sql_text(
                        "SELECT 1 FROM pg_tables "
                        "WHERE tablename = :collection_name "
                        "AND schemaname = current_schema()"
                    ),
                    {"collection_name": collection_name},
                )
                if not exists.scalar_one_or_none():
                    self.logger.info(f"Creating collection: {collection_name}")
                    create_sql = sql_text(
                        f'CREATE TABLE IF NOT EXISTS {table} ('
                            f'{PgVectorTableSchemeEnums.ID.value} bigserial PRIMARY KEY,'
                            f'{PgVectorTableSchemeEnums.TEXT.value} text, '
                            f'{PgVectorTableSchemeEnums.VECTOR.value} vector({embedding_size}), '
                            f'{PgVectorTableSchemeEnums.TEXT_SEARCH.value} tsvector '
                            f"GENERATED ALWAYS AS (to_tsvector('simple', "
                            f"coalesce({PgVectorTableSchemeEnums.TEXT.value}, ''))) STORED, "
                            f'{PgVectorTableSchemeEnums.METADATA.value} jsonb DEFAULT \'{{}}\', '
                            f'{PgVectorTableSchemeEnums.CHUNK_ID.value} integer, '
                            f'{PgVectorTableSchemeEnums.GENERATION_ID.value} uuid NOT NULL, '
                            f'FOREIGN KEY ({PgVectorTableSchemeEnums.CHUNK_ID.value}) REFERENCES chunks(chunk_id)'
                        ')'
                    )
                    await session.execute(create_sql)
                    unique_idx_sql = sql_text(
                        f'CREATE UNIQUE INDEX IF NOT EXISTS {unique_idx} '
                        f'ON {table} ({PgVectorTableSchemeEnums.GENERATION_ID.value}, {PgVectorTableSchemeEnums.CHUNK_ID.value})'
                    )
                    await session.execute(unique_idx_sql)

                    gen_idx_sql = sql_text(
                        f'CREATE INDEX IF NOT EXISTS {gen_idx} '
                        f'ON {table} ({PgVectorTableSchemeEnums.GENERATION_ID.value})'
                    )
                    await session.execute(gen_idx_sql)

                    keyword_idx_sql = sql_text(
                        f'CREATE INDEX IF NOT EXISTS {keyword_idx} '
                        f'ON {table} USING GIN ({PgVectorTableSchemeEnums.TEXT_SEARCH.value})'
                    )
                    await session.execute(keyword_idx_sql)

        # Upgrade collections created before hybrid search. Idempotent.
        await self.ensure_keyword_index(collection_name=collection_name)
        return True

    async def ensure_keyword_index(self, collection_name: str) -> bool:
        if not await self.is_collection_existed(collection_name=collection_name):
            return False

        table = _quote_ident(collection_name)
        column = PgVectorTableSchemeEnums.TEXT_SEARCH.value
        index = _quote_ident(f"ix_{collection_name}_text_search")

        async with self.db_client() as session:
            async with session.begin():
                await session.execute(
                    sql_text("SELECT pg_advisory_xact_lock(hashtext(:lock_name))"),
                    {"lock_name": f"keyword-index:{collection_name}"},
                )
                exists = await session.execute(
                    sql_text(
                        "SELECT 1 FROM information_schema.columns "
                        "WHERE table_schema = current_schema() "
                        "AND table_name = :collection_name "
                        "AND column_name = :column_name"
                    ),
                    {"collection_name": collection_name, "column_name": column},
                )
                if not exists.scalar_one_or_none():
                    await session.execute(sql_text(
                        f'ALTER TABLE {table} ADD COLUMN {column} tsvector '
                        f"GENERATED ALWAYS AS (to_tsvector('simple', "
                        f"coalesce({PgVectorTableSchemeEnums.TEXT.value}, ''))) STORED"
                    ))
                await session.execute(sql_text(
                    f'CREATE INDEX IF NOT EXISTS {index} '
                    f'ON {table} USING GIN ({column})'
                ))
        return True







    async def is_index_existed(self, collection_name: str) -> bool:
        index_name = self.default_index_name(collection_name)

        async with self.db_client() as session:
            async with session.begin():
                check_sql = sql_text(f"""
                                    SELECT 1
                                    FROM pg_indexes
                                    WHERE tablename = :collection_name
                                    AND indexname = :index_name
                                    AND schemaname = current_schema()
                                    """)
                results = await session.execute(check_sql, {"index_name": index_name, "collection_name": collection_name})

                return bool(results.scalar_one_or_none())


    async def _create_vector_index_in_session( self, session, collection_name: str,
                                              index_type: str, *, reset: bool = False) -> bool:

        index_name = self.default_index_name(collection_name)

        allowed_index_types = {item.value for item in PgVectorIndexTypeEnums}
        if index_type not in allowed_index_types:
            raise ValueError(
                f"Unsupported pgvector index type {index_type!r}; "
                f"supported: {sorted(allowed_index_types)}"
            )


        table = _quote_ident(collection_name)
        index = _quote_ident(index_name)

        await session.execute(
            sql_text("SELECT pg_advisory_xact_lock(hashtext(:lock_name))"),
            {"lock_name": index_name},
        )
        if reset:
            await session.execute(sql_text(f'DROP INDEX IF EXISTS {index}'))

        check_sql = sql_text("""
            SELECT 1
            FROM pg_indexes
            WHERE tablename = :collection_name
            AND indexname = :index_name
            AND schemaname = current_schema()
        """)
        exists = await session.execute(
            check_sql,
            {"index_name": index_name, "collection_name": collection_name},
        )
        if exists.scalar_one_or_none():
            return False

        count_sql = sql_text(f'SELECT COUNT(*) FROM {table}')
        records_count = (await session.execute(count_sql)).scalar_one()
        if records_count < self.index_threshold:
            return False

        self.logger.info(f"START: Creating vector index for collection: {collection_name}")
        create_idx_sql = sql_text(
            f'CREATE INDEX IF NOT EXISTS {index} ON {table} '
            f'USING {index_type} ({PgVectorTableSchemeEnums.VECTOR.value} {self.distance_method})'
        )
        await session.execute(create_idx_sql)
        self.logger.info(f"END: Created vector index for collection: {collection_name}")
        return True

    async def create_vector_index(self, collection_name: str,
                                        index_type: str = PgVectorIndexTypeEnums.HNSW.value):
        async with self.db_client() as session:
            async with session.begin():
                return await self._create_vector_index_in_session(
                    session, collection_name, index_type
                )


    async def reset_vector_index(self, collection_name: str,
                                        index_type: str = PgVectorIndexTypeEnums.HNSW.value) -> bool:
        async with self.db_client() as session:
            async with session.begin():
                return await self._create_vector_index_in_session(
                    session, collection_name, index_type, reset=True
                )


    async def insert_one(self, collection_name: str, text: str, vector: list,
                     metadata: dict = None,
                     record_id: str = None,
                     generation_id=None):

        is_collection_existed = await self.is_collection_existed(collection_name=collection_name)
        if not is_collection_existed:
            self.logger.error(f"Can not insert new record to non-existed collection: {collection_name}")
            return False

        if not record_id:
            self.logger.error(f"Can not insert new record without chunk_id: {collection_name}")
            return False

        if not generation_id:
            self.logger.error(f"Can not insert record without generation_id: {collection_name}")
            return False

        async with self.db_client() as session:
            async with session.begin():
                insert_sql = sql_text(f'''
                    INSERT INTO {_quote_ident(collection_name)}
                        ({PgVectorTableSchemeEnums.TEXT.value},
                        {PgVectorTableSchemeEnums.VECTOR.value},
                        {PgVectorTableSchemeEnums.METADATA.value},
                        {PgVectorTableSchemeEnums.CHUNK_ID.value},
                        {PgVectorTableSchemeEnums.GENERATION_ID.value})
                    VALUES (:text, :vector, :metadata, :chunk_id, :generation_id)
                    ON CONFLICT ({PgVectorTableSchemeEnums.GENERATION_ID.value}, {PgVectorTableSchemeEnums.CHUNK_ID.value})
                    DO UPDATE SET
                        {PgVectorTableSchemeEnums.TEXT.value} = EXCLUDED.{PgVectorTableSchemeEnums.TEXT.value},
                        {PgVectorTableSchemeEnums.VECTOR.value} = EXCLUDED.{PgVectorTableSchemeEnums.VECTOR.value},
                        {PgVectorTableSchemeEnums.METADATA.value} = EXCLUDED.{PgVectorTableSchemeEnums.METADATA.value}
                ''')

                metadata_json = json.dumps(metadata, ensure_ascii=False) if metadata is not None else "{}"
                await session.execute(insert_sql, {
                    'text': text,
                    'vector': "[" + ",".join([str(v) for v in vector]) + "]",
                    'metadata': metadata_json,
                    'chunk_id': record_id,
                    'generation_id': str(generation_id),
                })

            await self.create_vector_index(collection_name=collection_name)

        return True


    async def insert_many(self, collection_name: str, texts: list,
                         vectors: list, metadata: list = None,
                         record_ids: list = None, batch_size: int = 50,
                         generation_id=None):

        is_collection_existed = await self.is_collection_existed(collection_name=collection_name)
        if not is_collection_existed:
            self.logger.error(f"Can not insert new records to non-existed collection: {collection_name}")
            return False

        if not isinstance(batch_size, int) or batch_size <= 0:
            self.logger.error(f"Invalid batch_size for collection: {collection_name}")
            return False

        if record_ids is None:
            self.logger.error(f"Missing record_ids for collection: {collection_name}")
            return False

        if (
            not texts
            or len(texts) != len(vectors)
            or len(texts) != len(record_ids)
            or (metadata is not None and len(metadata) != len(texts))
        ):
            self.logger.error(f"Invalid data items for collection: {collection_name}")
            return False

        if not metadata:
            metadata = [None] * len(texts)

        if not generation_id:
            self.logger.error(f"Can not insert records without generation_id: {collection_name}")
            return False

        async with self.db_client() as session:
            async with session.begin():
                for i in range(0, len(texts), batch_size):
                    batch_texts = texts[i:i+batch_size]
                    batch_vectors = vectors[i:i + batch_size]
                    batch_metadata = metadata[i:i + batch_size]
                    batch_record_ids = record_ids[i:i + batch_size]

                    values = []

                    for _text, _vector, _metadata, _record_id in zip(batch_texts, batch_vectors, batch_metadata, batch_record_ids):

                        metadata_json = json.dumps(_metadata, ensure_ascii=False) if _metadata is not None else "{}"
                        values.append({
                            'text': _text,
                            'vector': "[" + ",".join([str(v) for v in _vector]) + "]",
                            'metadata': metadata_json,
                            'chunk_id': _record_id,
                            'generation_id': str(generation_id),
                        })

                    batch_insert_sql = sql_text(f'''
                        INSERT INTO {_quote_ident(collection_name)}
                            ({PgVectorTableSchemeEnums.TEXT.value},
                            {PgVectorTableSchemeEnums.VECTOR.value},
                            {PgVectorTableSchemeEnums.METADATA.value},
                            {PgVectorTableSchemeEnums.CHUNK_ID.value},
                            {PgVectorTableSchemeEnums.GENERATION_ID.value})
                        VALUES (:text, :vector, :metadata, :chunk_id, :generation_id)
                        ON CONFLICT ({PgVectorTableSchemeEnums.GENERATION_ID.value}, {PgVectorTableSchemeEnums.CHUNK_ID.value})
                        DO UPDATE SET
                            {PgVectorTableSchemeEnums.TEXT.value} = EXCLUDED.{PgVectorTableSchemeEnums.TEXT.value},
                            {PgVectorTableSchemeEnums.VECTOR.value} = EXCLUDED.{PgVectorTableSchemeEnums.VECTOR.value},
                            {PgVectorTableSchemeEnums.METADATA.value} = EXCLUDED.{PgVectorTableSchemeEnums.METADATA.value}
                    ''')
                    await session.execute(batch_insert_sql, values)

        await self.create_vector_index(collection_name=collection_name)

        return True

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
        if not generation_id:
            self.logger.error("generation_id is required for search: %s", collection_name)
            return False
        if project_id is None or department_id is None:
            self.logger.error("project_id and department_id are required for scoped search")
            return False
        if not await self.is_collection_existed(collection_name=collection_name):
            self.logger.error(
                "Cannot search a missing vector collection: %s", collection_name
            )
            return False

        vector_value = "[" + ",".join(str(value) for value in vector) + "]"
        table = _quote_ident(collection_name)
        vec_col = PgVectorTableSchemeEnums.VECTOR.value
        text_col = PgVectorTableSchemeEnums.TEXT.value
        chunk_col = PgVectorTableSchemeEnums.CHUNK_ID.value
        metadata_col = PgVectorTableSchemeEnums.METADATA.value
        generation_col = PgVectorTableSchemeEnums.GENERATION_ID.value
        text_search_col = PgVectorTableSchemeEnums.TEXT_SEARCH.value

        if self.distance_method == PgVectorDistanceMethodEnums.COSINE.value:
            score_expr = f"1 - (v.{vec_col} <=> :vector)"
            hybrid_score_expr = f"1 - (f.{vec_col} <=> :vector)"
            order_expr = f"v.{vec_col} <=> :vector"
            hybrid_order_expr = f"filtered.{vec_col} <=> :vector"
        elif self.distance_method == PgVectorDistanceMethodEnums.DOT.value:
            score_expr = f"- (v.{vec_col} <#> :vector)"
            hybrid_score_expr = f"- (f.{vec_col} <#> :vector)"
            order_expr = f"v.{vec_col} <#> :vector"
            hybrid_order_expr = f"filtered.{vec_col} <#> :vector"
        else:
            raise ValueError(f"Unsupported pgvector distance method: {self.distance_method}")

        # Both retrieval branches must apply the same project, generation,
        # department/General and metadata filters before ranking.
        filters = [
            f"v.{generation_col} = p.active_generation_id",
            "c.chunk_project_id = p.project_id",
            "a.asset_project_id = p.project_id",
            "c.chunk_retired_at IS NULL",
            "c.chunk_batch_id IS NULL",
            (
                "(a.department_id = :department_id "
                "OR (a.department_id IS NULL AND a.is_general IS TRUE))"
            ),
        ]
        params = {
            "vector": vector_value,
            "limit": int(limit),
            "project_id": int(project_id),
            "department_id": int(department_id),
        }

        if language:
            filters.append(f"v.{metadata_col}->>'language' = :language")
            params["language"] = language
        if doc_type:
            filters.append(f"v.{metadata_col}->>'doc_type' = :doc_type")
            params["doc_type"] = doc_type
        if as_of:
            # Keep undated chunks visible; exclude documents that become
            # effective after the requested reference date.
            filters.append(
                f"(v.{metadata_col}->>'effective_date' IS NULL "
                f"OR v.{metadata_col}->>'effective_date' <= :as_of)"
            )
            params["as_of"] = str(as_of)

        where_clause = "\n            AND ".join(filters)

        # Read the active generation from projects in the same SQL statement
        # as retrieval. This avoids using a generation ID that became stale
        # while a reset was activating its replacement generation.
        if self.hybrid_search_enabled and query_text and query_text.strip():
            # Match any meaningful query term instead of requiring every term.
            # The raw question is kept for the vector branch; the keyword branch
            # uses tokenised terms joined by the websearch OR operator.
            keyword_query = build_keyword_query(query_text) or query_text

            candidate_limit = max(int(limit), int(self.hybrid_candidate_limit))
            params["candidate_limit"] = candidate_limit
            params["query_text"] = keyword_query
            params["rrf_k"] = int(self.rrf_k)
            query = sql_text(
                f"""
                WITH filtered AS (
                    SELECT
                        v.id AS id,
                        v.{text_col} AS text,
                        v.{vec_col} AS vector,
                        v.{chunk_col} AS chunk_id,
                        v.{metadata_col} AS doc_metadata,
                        v.{text_search_col} AS text_search,
                        c.chunk_hash AS chunk_hash
                    FROM {table} AS v
                    JOIN projects AS p
                        ON p.project_id = :project_id
                    JOIN chunks AS c
                        ON c.chunk_id = v.{chunk_col}
                    JOIN assets AS a
                        ON a.asset_id = c.chunk_asset_id
                    WHERE {where_clause}
                ),
                vector_candidates AS (
                    SELECT id, ROW_NUMBER() OVER (ORDER BY distance ASC) AS rank
                    FROM (
                        SELECT id, ({hybrid_order_expr}) AS distance
                        FROM filtered
                    ) AS distances
                    ORDER BY distance ASC
                    LIMIT :candidate_limit
                ),
                keyword_candidates AS (
                    SELECT
                        id,
                        keyword_score,
                        ROW_NUMBER() OVER (ORDER BY keyword_score DESC, id ASC) AS rank
                    FROM (
                        SELECT
                            id,
                            ts_rank_cd(
                                text_search,
                                websearch_to_tsquery('simple', :query_text)
                            ) AS keyword_score
                        FROM filtered
                        WHERE text_search @@ websearch_to_tsquery('simple', :query_text)
                    ) AS keyword_matches
                    ORDER BY keyword_score DESC, id ASC
                    LIMIT :candidate_limit
                ),
                fused AS (
                    SELECT id, SUM(1.0 / (:rrf_k + rank)) AS rrf_score
                    FROM (
                        SELECT id, rank FROM vector_candidates
                        UNION ALL
                        SELECT id, rank FROM keyword_candidates
                    ) AS ranked
                    GROUP BY id
                )
                SELECT
                    f.{text_col} AS text,
                    {hybrid_score_expr} AS score,
                    f.{chunk_col} AS chunk_id,
                    f.doc_metadata AS doc_metadata,
                    f.chunk_hash AS chunk_hash,
                    fused.rrf_score AS rrf_score,
                    vc.rank AS vector_rank,
                    kc.rank AS keyword_rank,
                    kc.keyword_score AS keyword_score
                FROM fused
                JOIN filtered AS f ON f.id = fused.id
                LEFT JOIN vector_candidates AS vc ON vc.id = fused.id
                LEFT JOIN keyword_candidates AS kc ON kc.id = fused.id
                ORDER BY fused.rrf_score DESC, f.id ASC
                LIMIT :limit
                """
            )
        else:
            query = sql_text(
                f"""
                SELECT
                    v.{text_col} AS text,
                    {score_expr} AS score,
                    v.{chunk_col} AS chunk_id,
                    v.{metadata_col} AS doc_metadata,
                    c.chunk_hash AS chunk_hash
                FROM {table} AS v
                JOIN projects AS p
                    ON p.project_id = :project_id
                JOIN chunks AS c
                    ON c.chunk_id = v.{chunk_col}
                JOIN assets AS a
                    ON a.asset_id = c.chunk_asset_id
                WHERE {where_clause}
                ORDER BY {order_expr} ASC
                LIMIT :limit
                """
            )

        async with self.db_client() as session:
            async with session.begin():
                if getattr(self, "hnsw_ef_search", None):
                    candidate_limit = int(params.get("candidate_limit", limit))
                    await session.execute(
                        sql_text("SELECT set_config('hnsw.ef_search', :value, true)"),
                        {"value": str(max(int(self.hnsw_ef_search), candidate_limit))},
                    )
                result = await session.execute(query, params)
                records = result.fetchall()

        documents = []
        for record in records:
            metadata = _parse_metadata(record.doc_metadata)
            chunk_hash = getattr(record, "chunk_hash", None)
            if chunk_hash:
                metadata["chunk_hash"] = chunk_hash
            if getattr(record, "rrf_score", None) is not None:
                metadata["rrf_score"] = float(record.rrf_score)
                metadata["vector_rank"] = getattr(record, "vector_rank", None)
                metadata["keyword_rank"] = getattr(record, "keyword_rank", None)
                keyword_score = getattr(record, "keyword_score", None)
                metadata["keyword_score"] = (
                    float(keyword_score) if keyword_score is not None else None
                )
            documents.append(
                RetrievedDocument(
                    text=record.text,
                    score=float(record.score),
                    chunk_id=record.chunk_id,
                    metadata=metadata,
                )
            )
        return documents


    async def delete_generation_vectors(self, collection_name: str, generation_id):
        if not await self.is_collection_existed(collection_name):
            return 0
        async with self.db_client() as session:
            async with session.begin():
                result = await session.execute(sql_text(
                    f'DELETE FROM {_quote_ident(collection_name)} WHERE generation_id = :generation_id'
                ), {"generation_id": generation_id})
                return result.rowcount