# ======================================================
# Import Libs
# ======================================================

import uuid

from sqlalchemy import delete, func, and_, or_
from sqlalchemy.future import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .BaseDataModel import BaseDataModel
from .db_schemes import DataChunk

# ======================================================
# Func.
# ======================================================
# - ChunkModel — data access for document chunks
#   - __init__ — initialize instance state and dependencies
#   - create_instance — build a DAO bound to the current DB session
#   - create_chunk — persist a single text chunk
#   - get_chunk — fetch one chunk by id
#   - insert_many_chunks — bulk insert chunks for a project
#   - delete_chunks_by_project_id — remove all chunks for a project
#   - get_project_chunks — list chunks for a project
#   - get_total_chunks_count — count stored chunks for a project
# ======================================================

class ChunkModel(BaseDataModel):

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)

    @classmethod
    async def create_instance(cls, db_client: object):
        return cls(db_client)
    
    @staticmethod
    def _extract_page_refs(metadata: dict | None) -> set[int]:
        """Extract page numbers from current and legacy chunk metadata."""
        if not isinstance(metadata, dict):
            return set()

        candidates = []

        page_refs = metadata.get("page_refs")
        if isinstance(page_refs, (list, tuple, set)):
            candidates.extend(page_refs)

        # Include legacy fields so older chunks retain their known references.
        candidates.extend([
            metadata.get("page"),
            metadata.get("page_end"),
        ])

        refs = set()

        for value in candidates:
            if value is None or isinstance(value, bool):
                continue

            try:
                page = int(value)
            except (TypeError, ValueError):
                continue

            if page > 0:
                refs.add(page)

        return refs

    @classmethod
    def _merge_chunk_metadata(
        cls,
        existing_metadata: dict | None,
        incoming_metadata: dict | None,
    ) -> dict:
        """Preserve existing metadata and merge distinct page references."""
        existing = (
            dict(existing_metadata)
            if isinstance(existing_metadata, dict)
            else {}
        )
        incoming = (
            dict(incoming_metadata)
            if isinstance(incoming_metadata, dict)
            else {}
        )

        for key, value in incoming.items():
            if key not in existing or existing[key] is None:
                existing[key] = value

        page_refs = (
            cls._extract_page_refs(existing_metadata)
            | cls._extract_page_refs(incoming_metadata)
        )

        if page_refs:
            existing["page_refs"] = sorted(page_refs)

        return existing

    @classmethod
    def _dedupe_chunks_with_page_refs(cls, chunks: list) -> list:
        """Deduplicate chunks by asset/hash while merging their page metadata."""
        unique_chunks = []
        chunks_by_key = {}

        for chunk in chunks:
            chunk.chunk_metadata = cls._merge_chunk_metadata(
                {},
                chunk.chunk_metadata,
            )

            # NULL hashes are excluded from the database's unique index.
            # Keep these records separate as well.
            if chunk.chunk_hash is None:
                unique_chunks.append(chunk)
                continue

            key = (chunk.chunk_asset_id, chunk.chunk_hash)
            existing = chunks_by_key.get(key)

            if existing is None:
                chunks_by_key[key] = chunk
                unique_chunks.append(chunk)
            else:
                existing.chunk_metadata = cls._merge_chunk_metadata(
                    existing.chunk_metadata,
                    chunk.chunk_metadata,
                )

        return unique_chunks

    async def create_chunk(self, chunk: DataChunk):
        async with self.db_client() as session:
            session.add(chunk)
            await session.commit()
            await session.refresh(chunk)

        return chunk

    async def get_chunk(self, chunk_id: int):
        async with self.db_client() as session:
            result = await session.execute(
                select(DataChunk).where(DataChunk.chunk_id == chunk_id)
            )
            chunk = result.scalar_one_or_none()

        return chunk



    async def insert_many_chunks(self, chunks: list, batch_size: int = 100):
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")

        async with self.db_client() as session:
            async with session.begin():
                for i in range(0, len(chunks), batch_size):
                    session.add_all(chunks[i:i + batch_size])
                    await session.flush()

        return len(chunks)




    async def delete_chunks_by_project_id(self, project_id: int):
        async with self.db_client() as session:
            stmt = delete(DataChunk).where(DataChunk.chunk_project_id == project_id)
            result = await session.execute(stmt)
            await session.commit()

        return result.rowcount

    async def get_project_chunks(
        self,
        project_id: int,
        page_size: int = 50,
        last_chunk_order: int | None = None,
        last_chunk_id: int | None = None,
        max_chunk_id: int | None = None,
        index_batch_id=None,
    ):
        async with self.db_client() as session:
            stmt = select(DataChunk).where(
                DataChunk.chunk_project_id == project_id,
                DataChunk.chunk_retired_at.is_(None),
            )

            if index_batch_id is None:
                stmt = stmt.where(DataChunk.chunk_batch_id.is_(None))
            else:
                stmt = stmt.where(DataChunk.chunk_batch_id == index_batch_id)

            if max_chunk_id is not None:
                stmt = stmt.where(DataChunk.chunk_id <= max_chunk_id)

            if last_chunk_order is not None and last_chunk_id is not None:
                stmt = stmt.where(
                    (DataChunk.chunk_order > last_chunk_order)
                    | (
                        (DataChunk.chunk_order == last_chunk_order)
                        & (DataChunk.chunk_id > last_chunk_id)
                    )
                )

            stmt = stmt.order_by(
                DataChunk.chunk_order,
                DataChunk.chunk_id,
            ).limit(page_size)

            result = await session.execute(stmt)
            return result.scalars().all()


    async def get_total_chunks_count(
        self,
        project_id: int,
        max_chunk_id: int | None = None,
        index_batch_id=None,
    ):
        async with self.db_client() as session:
            stmt = select(func.count(DataChunk.chunk_id)).where(
                DataChunk.chunk_project_id == project_id,
                DataChunk.chunk_retired_at.is_(None),
            )

            if index_batch_id is None:
                stmt = stmt.where(DataChunk.chunk_batch_id.is_(None))
            else:
                stmt = stmt.where(DataChunk.chunk_batch_id == index_batch_id)

            if max_chunk_id is not None:
                stmt = stmt.where(DataChunk.chunk_id <= max_chunk_id)

            result = await session.execute(stmt)
            return result.scalar_one()


    async def insert_new_chunks(self, chunks: list, batch_size: int = 100):
        """Insert unique chunks and merge page references on duplicates."""
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")

        input_count = len(chunks)
        unique_chunks = self._dedupe_chunks_with_page_refs(chunks)
        inserted = 0

        async with self.db_client() as session:
            async with session.begin():
                for start in range(0, len(unique_chunks), batch_size):
                    batch = unique_chunks[start:start + batch_size]

                    rows = [
                        {
                            "chunk_text": item.chunk_text,
                            "chunk_metadata": item.chunk_metadata,
                            "chunk_order": item.chunk_order,
                            "chunk_project_id": item.chunk_project_id,
                            "chunk_asset_id": item.chunk_asset_id,
                            "chunk_hash": item.chunk_hash,
                        }
                        for item in batch
                    ]

                    statement = (
                        pg_insert(DataChunk)
                        .values(rows)
                        .on_conflict_do_nothing(
                            index_elements=[
                                DataChunk.chunk_asset_id,
                                DataChunk.chunk_hash,
                            ],
                            index_where=and_(
                                DataChunk.chunk_hash.is_not(None),
                                DataChunk.chunk_batch_id.is_(None),
                                DataChunk.chunk_retired_at.is_(None),
                            ),
                        )
                        .returning(DataChunk.chunk_id)
                    )

                    result = await session.execute(statement)
                    inserted += len(result.fetchall())

                    # Merge page references into both newly inserted rows
                    # and existing active rows that conflicted on asset/hash.
                    merge_items = [
                        item
                        for item in batch
                        if (
                            item.chunk_hash is not None
                            and self._extract_page_refs(item.chunk_metadata)
                        )
                    ]

                    if not merge_items:
                        continue

                    incoming_by_key = {
                        (item.chunk_asset_id, item.chunk_hash): item.chunk_metadata
                        for item in merge_items
                    }

                    conditions = [
                        and_(
                            DataChunk.chunk_asset_id == item.chunk_asset_id,
                            DataChunk.chunk_hash == item.chunk_hash,
                        )
                        for item in merge_items
                    ]

                    existing_result = await session.execute(
                        select(DataChunk)
                        .where(
                            DataChunk.chunk_batch_id.is_(None),
                            DataChunk.chunk_retired_at.is_(None),
                            or_(*conditions),
                        )
                        .with_for_update()
                    )

                    for stored_chunk in existing_result.scalars().all():
                        key = (
                            stored_chunk.chunk_asset_id,
                            stored_chunk.chunk_hash,
                        )
                        stored_chunk.chunk_metadata = self._merge_chunk_metadata(
                            stored_chunk.chunk_metadata,
                            incoming_by_key[key],
                        )
        return {
            "inserted": inserted,
            "skipped_duplicates": input_count - inserted,
        }


    async def get_max_chunk_id(self, project_id: int, index_batch_id=None):
        async with self.db_client() as session:
            stmt = select(func.max(DataChunk.chunk_id)).where(
                DataChunk.chunk_project_id == project_id,
                DataChunk.chunk_retired_at.is_(None),
            )

            if index_batch_id is None:
                stmt = stmt.where(DataChunk.chunk_batch_id.is_(None))
            else:
                stmt = stmt.where(DataChunk.chunk_batch_id == index_batch_id)

            result = await session.execute(stmt)
            return result.scalar_one_or_none()

    async def insert_staged_chunks(self, chunks: list, batch_size: int = 100):
        """Insert reset-staging chunks. Dedup within the batch in-memory.
        Do NOT use the partial unique ON CONFLICT (it excludes staged rows)."""
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")

        unique_chunks = self._dedupe_chunks_with_page_refs(chunks)

        inserted = 0
        async with self.db_client() as session:
            async with session.begin():
                for start in range(0, len(unique_chunks), batch_size):
                    batch = unique_chunks[start:start + batch_size]
                    rows = [
                        {
                            "chunk_text": item.chunk_text,
                            "chunk_metadata": item.chunk_metadata,
                            "chunk_order": item.chunk_order,
                            "chunk_project_id": item.chunk_project_id,
                            "chunk_asset_id": item.chunk_asset_id,
                            "chunk_hash": item.chunk_hash,
                            "chunk_batch_id": item.chunk_batch_id,
                        }
                        for item in batch
                    ]
                    statement = pg_insert(DataChunk).values(rows).returning(DataChunk.chunk_id)
                    result = await session.execute(statement)
                    inserted += len(result.fetchall())

        return {
            "inserted": inserted,
            "skipped_duplicates": len(chunks) - inserted,
        }

    async def delete_staged_chunks_by_batch(self, project_id: int, index_batch_id):
        """Delete staged rows for a failed/terminal reset batch (cleanup)."""
        if isinstance(index_batch_id, str):
            index_batch_id = uuid.UUID(index_batch_id)
        async with self.db_client() as session:
            stmt = delete(DataChunk).where(
                DataChunk.chunk_project_id == project_id,
                DataChunk.chunk_batch_id == index_batch_id,
                DataChunk.chunk_retired_at.is_(None),
            )
            result = await session.execute(stmt)
            await session.commit()
        return result.rowcount

    async def delete_retired_unreferenced_chunks(self, project_id: int):
        """Best-effort delete of retired chunks no longer needed.

        Caller must handle IntegrityError (FK from vectors) by keeping rows for
        later cleanup. We only target retired rows for the project.
        """
        async with self.db_client() as session:
            stmt = delete(DataChunk).where(
                DataChunk.chunk_project_id == project_id,
                DataChunk.chunk_retired_at.is_not(None),
            )
            result = await session.execute(stmt)
            await session.commit()
        return result.rowcount