from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from models.ChunkModel import ChunkModel
from utils.chunk_hash import compute_chunk_hash, normalize_chunk_text
import uuid

# ---------------------------------------------------------
# Fake database result
# ---------------------------------------------------------

class _Result:
    def __init__(self, count):
        self.count = count

    def fetchall(self):
        return [(i,) for i in range(self.count)]
    
    def scalars(self):
        return self

    def all(self):
        return []


# ---------------------------------------------------------
# Fake transaction context manager
# ---------------------------------------------------------

class _Transaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False


# ---------------------------------------------------------
# Fake asynchronous database session
# ---------------------------------------------------------

class _Session:
    """
    Fake AsyncSession for testing insert_new_chunks.

    skip_per_call simulates how many duplicate rows PostgreSQL
    ignores during each insert statement.
    """

    def __init__(self, skip_per_call=0):
        self.skip_per_call = skip_per_call
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    def begin(self):
        return _Transaction()

    async def execute(self, statement, rows=None):
        groups = getattr(statement, "_multi_values", ()) or ()

        if not groups:
            return _Result(0)

        if rows is None:
            rows = _extract_insert_rows(statement)

        self.calls.append((statement, rows))

        inserted_count = max(
            0,
            len(rows) - self.skip_per_call,
        )

        return _Result(inserted_count)


# ---------------------------------------------------------
# Extract rows from SQLAlchemy INSERT ... VALUES statement
# ---------------------------------------------------------

def _extract_insert_rows(statement):
    """Extract INSERT rows and normalize SQLAlchemy column keys to strings."""

    def normalize_row(row):
        return {
            getattr(key, "key", key): value
            for key, value in row.items()
        }

    extracted = []
    groups = getattr(statement, "_multi_values", ()) or ()

    for group in groups:
        if isinstance(group, dict):
            extracted.append(normalize_row(group))

        elif isinstance(group, (list, tuple)):
            for row in group:
                extracted.append(normalize_row(row))

    return extracted


# ---------------------------------------------------------
# Fake database client
# ---------------------------------------------------------

class _DbClient:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


# ---------------------------------------------------------
# Test chunk factory
# ---------------------------------------------------------

def _chunk(text, asset_id=1, order=1, page=1, batch_id=None):
    return SimpleNamespace(
        chunk_text=text,
        chunk_metadata={
            "source": "a.txt",
            "page": page,
            "page_refs": [page],
        },
        chunk_order=order,
        chunk_project_id=1,
        chunk_asset_id=asset_id,
        chunk_hash=compute_chunk_hash(text),
        chunk_batch_id=batch_id,
    )

# =========================================================
# Hash tests
# =========================================================

def test_hash_ignores_spacing_but_keeps_case():
    # Guide (Task 3.1): keep case because case can matter in abbreviations/codes.
    first = "Annual  Leave\nPolicy "
    second = "Annual Leave Policy"
    different_case = "annual leave policy"

    assert compute_chunk_hash(first) == compute_chunk_hash(second)
    assert compute_chunk_hash(first) != compute_chunk_hash(different_case)


def test_hash_differs_for_different_text():
    assert compute_chunk_hash("25 days") != compute_chunk_hash("26 days")


def test_hash_folds_arabic_presentation_forms():
    first = "\ufee3\ufef4\ufee3"
    second = "\u0645\u064a\u0645"

    assert normalize_chunk_text(first) == normalize_chunk_text(second)


# =========================================================
# INSERT statement tests
# =========================================================

@pytest.mark.asyncio
async def test_statement_skips_conflicts_on_asset_and_hash():
    session = _Session()
    model = ChunkModel(_DbClient(session))

    await model.insert_new_chunks([
        _chunk("a"),
    ])

    assert len(session.calls) == 1

    statement, rows = session.calls[0]

    sql = str(
        statement.compile(dialect=postgresql.dialect())
    )

    assert "ON CONFLICT (chunk_asset_id, chunk_hash)" in sql
    assert "WHERE chunk_hash IS NOT NULL" in sql
    assert "DO NOTHING" in sql
    assert "RETURNING chunks.chunk_id" in sql


@pytest.mark.asyncio
async def test_rows_are_sent_in_batches_and_counts_are_summed():
    session = _Session(skip_per_call=1)
    model = ChunkModel(_DbClient(session))

    chunks = [
        _chunk(f"t{i}", order=i)
        for i in range(5)
    ]

    stats = await model.insert_new_chunks(
        chunks,
        batch_size=2,
    )

    assert len(session.calls) == 3

    assert [
        len(rows)
        for _, rows in session.calls
    ] == [2, 2, 1]

    assert stats == {
        "inserted": 2,
        "skipped_duplicates": 3,
    }


@pytest.mark.asyncio
async def test_rows_carry_hash_and_asset():
    session = _Session()
    model = ChunkModel(_DbClient(session))

    await model.insert_new_chunks([
        _chunk("a", asset_id=7),
    ])

    assert len(session.calls) == 1

    statement, rows = session.calls[0]

    assert len(rows) == 1

    row = rows[0]

    assert row["chunk_asset_id"] == 7
    assert row["chunk_hash"] == compute_chunk_hash("a")
    assert row["chunk_text"] == "a"


@pytest.mark.asyncio
async def test_empty_input_inserts_nothing():
    session = _Session()
    model = ChunkModel(_DbClient(session))

    stats = await model.insert_new_chunks([])

    assert stats == {
        "inserted": 0,
        "skipped_duplicates": 0,
    }

    assert session.calls == []


@pytest.mark.asyncio
async def test_zero_batch_size_is_rejected():
    session = _Session()
    model = ChunkModel(_DbClient(session))

    with pytest.raises(
        ValueError,
        match="batch_size must be at least 1",
    ):
        await model.insert_new_chunks(
            [_chunk("a")],
            batch_size=0,
        )

@pytest.mark.asyncio
async def test_duplicate_input_chunks_merge_page_refs_before_insert():
    session = _Session()
    model = ChunkModel(_DbClient(session))

    stats = await model.insert_new_chunks([
        _chunk("same text", order=1, page=2),
        _chunk("same text", order=2, page=8),
    ])

    assert stats == {
        "inserted": 1,
        "skipped_duplicates": 1,
    }

    assert len(session.calls) == 1

    _, rows = session.calls[0]

    assert len(rows) == 1
    assert rows[0]["chunk_metadata"]["page"] == 2
    assert rows[0]["chunk_metadata"]["page_refs"] == [2, 8]


@pytest.mark.asyncio
async def test_staged_duplicates_merge_page_refs_before_insert():
    session = _Session()
    model = ChunkModel(_DbClient(session))

    batch_id = uuid.UUID("00000000-0000-0000-0000-000000000001")    

    stats = await model.insert_staged_chunks([
        _chunk("same text", order=1, page=2, batch_id=batch_id),
        _chunk("same text", order=2, page=8, batch_id=batch_id),
    ])

    assert stats == {
        "inserted": 1,
        "skipped_duplicates": 1,
    }

    assert len(session.calls) == 1

    _, rows = session.calls[0]

    assert len(rows) == 1
    assert rows[0]["chunk_metadata"]["page"] == 2
    assert rows[0]["chunk_metadata"]["page_refs"] == [2, 8]
    assert rows[0]["chunk_batch_id"] == batch_id