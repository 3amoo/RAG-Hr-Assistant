# ======================================================
# Import Libs
# ======================================================

from sqlalchemy import delete, func
from sqlalchemy.future import select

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
        last_chunk_order: int = None,
        last_chunk_id: int = None,
    ):
        async with self.db_client() as session:
            stmt = select(DataChunk).where(DataChunk.chunk_project_id == project_id)

            if last_chunk_order is not None and last_chunk_id is not None:
                stmt = stmt.where(
                    (DataChunk.chunk_order > last_chunk_order)
                    | (
                        (DataChunk.chunk_order == last_chunk_order)
                        & (DataChunk.chunk_id > last_chunk_id)
                    )
                )

            stmt = stmt.order_by(DataChunk.chunk_order, DataChunk.chunk_id).limit(page_size)
            result = await session.execute(stmt)
            records = result.scalars().all()

        return records

    async def get_total_chunks_count(self, project_id: int):
        async with self.db_client() as session:
            count_sql = select(func.count(DataChunk.chunk_id)).where(
                DataChunk.chunk_project_id == project_id
            )
            records_count = await session.execute(count_sql)
            total_count = records_count.scalar()

        return total_count
