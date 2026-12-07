"""Integration tests for chunk de-duplication against real PostgreSQL.

Skipped unless TEST_DATABASE_URL is set.

IMPORTANT:
This test drops and recreates the public schema.
Use only a dedicated, disposable test database.
Never use your development or production database.
"""

import asyncio
import os

import pytest
import pytest_asyncio

from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from models.ChunkModel import ChunkModel
from models.db_schemes import (
    Asset,
    DataChunk,
    Project,
    SQLAlchemyBase,
)
from utils.chunk_hash import compute_chunk_hash


DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="TEST_DATABASE_URL is not set",
)


def _validate_test_database():
    """Refuse to run destructive tests against a database without a _test suffix."""
    if not DATABASE_URL:
        return

    database_name = make_url(DATABASE_URL).database

    if not database_name or not database_name.endswith("_test"):
        raise RuntimeError(
            "Refusing to run destructive integration tests. "
            "The database name must end with '_test'."
        )


async def _reset_schema(conn):
    # This is safe only because the test database is disposable.
    await conn.execute(text("DROP SCHEMA public CASCADE"))
    await conn.execute(text("CREATE SCHEMA public"))


@pytest_asyncio.fixture
async def db_client():
    _validate_test_database()

    engine = create_async_engine(DATABASE_URL)

    async with engine.begin() as conn:
        await _reset_schema(conn)
        await conn.run_sync(SQLAlchemyBase.metadata.create_all)

    client = sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with client() as session:
        async with session.begin():
            session.add(Project(project_id=1))
            await session.flush()

            for asset_id, name in (
                (1, "a.txt"),
                (2, "b.txt"),
            ):
                session.add(
                    Asset(
                        asset_id=asset_id,
                        asset_type="FILE",
                        asset_name=name,
                        asset_size=1,
                        asset_project_id=1,
                    )
                )

    yield client

    async with engine.begin() as conn:
        await _reset_schema(conn)

    await engine.dispose()


def _chunk(text, asset_id=1, order=1, page=1):
    return DataChunk(
        chunk_text=text,
        chunk_metadata={
            "source": f"asset{asset_id}",
            "page": page,
            "page_refs": [page],
        },
        chunk_order=order,
        chunk_project_id=1,
        chunk_asset_id=asset_id,
        chunk_hash=compute_chunk_hash(text),
    )


async def _count(db_client, asset_id=None):
    async with db_client() as session:
        stmt = select(func.count(DataChunk.chunk_id))

        if asset_id is not None:
            stmt = stmt.where(
                DataChunk.chunk_asset_id == asset_id
            )

        return (await session.execute(stmt)).scalar()


@pytest.mark.asyncio
async def test_processing_same_asset_twice_inserts_nothing_new(db_client):
    model = ChunkModel(db_client)

    first = await model.insert_new_chunks([
        _chunk("one"),
        _chunk("two", order=2),
    ])

    second = await model.insert_new_chunks([
        _chunk("one"),
        _chunk("two", order=2),
    ])

    assert first == {
        "inserted": 2,
        "skipped_duplicates": 0,
    }

    assert second == {
        "inserted": 0,
        "skipped_duplicates": 2,
    }

    assert await _count(db_client) == 2

@pytest.mark.asyncio
async def test_reprocessing_same_chunk_merges_page_references(db_client):
    model = ChunkModel(db_client)

    first = await model.insert_new_chunks([
        _chunk("repeated policy text", page=2),
    ])

    second = await model.insert_new_chunks([
        _chunk("repeated policy text", page=8),
    ])

    assert first == {
        "inserted": 1,
        "skipped_duplicates": 0,
    }

    assert second == {
        "inserted": 0,
        "skipped_duplicates": 1,
    }

    async with db_client() as session:
        stored_chunk = (
            await session.execute(
                select(DataChunk).where(
                    DataChunk.chunk_asset_id == 1,
                    DataChunk.chunk_hash
                    == compute_chunk_hash("repeated policy text"),
                )
            )
        ).scalar_one()

    assert stored_chunk.chunk_metadata["page"] == 2
    assert stored_chunk.chunk_metadata["page_refs"] == [2, 8]
    assert await _count(db_client, asset_id=1) == 1

@pytest.mark.asyncio
async def test_same_text_in_different_assets_keeps_both_sources(db_client):
    model = ChunkModel(db_client)

    await model.insert_new_chunks([
        _chunk("footer text", asset_id=1),
    ])

    stats = await model.insert_new_chunks([
        _chunk("footer text", asset_id=2),
    ])

    assert stats["inserted"] == 1

    async with db_client() as session:
        rows = (
            await session.execute(
                select(DataChunk.chunk_asset_id)
            )
        ).scalars().all()

    assert sorted(rows) == [1, 2]


@pytest.mark.asyncio
async def test_duplicates_inside_one_batch_are_inserted_once(db_client):
    model = ChunkModel(db_client)

    stats = await model.insert_new_chunks([
        _chunk("same"),
        _chunk("  same ", order=2),
        _chunk("other", order=3),
    ])

    assert stats == {
        "inserted": 2,
        "skipped_duplicates": 1,
    }


@pytest.mark.asyncio
async def test_batches_smaller_than_input_still_dedupe_across_batches(
    db_client,
):
    model = ChunkModel(db_client)

    chunks = [
        _chunk("x"),
        _chunk("y", order=2),
        _chunk("x", order=3),
    ]

    stats = await model.insert_new_chunks(
        chunks,
        batch_size=1,
    )

    assert stats == {
        "inserted": 2,
        "skipped_duplicates": 1,
    }


@pytest.mark.asyncio
async def test_concurrent_inserts_of_same_chunks_do_not_fail(db_client):
    model = ChunkModel(db_client)

    def batch():
        return [
            _chunk(f"text {i}", order=i)
            for i in range(30)
        ]

    results = await asyncio.gather(
        *[
            model.insert_new_chunks(batch())
            for _ in range(5)
        ]
    )

    assert sum(r["inserted"] for r in results) == 30

    assert await _count(db_client, asset_id=1) == 30


@pytest.mark.asyncio
async def test_legacy_rows_without_hash_do_not_block_inserts(db_client):
    model = ChunkModel(db_client)

    legacy = _chunk("legacy")
    legacy.chunk_hash = None

    await model.insert_many_chunks([
        legacy,
        _chunk("legacy", order=2),
    ])

    legacy_copy = _chunk("legacy", order=3)
    legacy_copy.chunk_hash = None

    stats = await model.insert_new_chunks([
        legacy_copy,
    ])

    # NULL hashes do not conflict with the unique index.
    assert stats["inserted"] == 1