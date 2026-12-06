"""Integration tests for Part 7 conversation history against real PostgreSQL.

Skipped unless TEST_DATABASE_URL is set.

IMPORTANT:
This test drops and recreates the public schema in the configured test DB.
Use only a dedicated, disposable test database whose name ends with '_test'.
Never point this at development or production.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from models.ConversationModel import ConversationModel
from models.db_schemes import Conversation, ConversationMessage, Department, Project

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="TEST_DATABASE_URL is not set",
)


def _validate_test_database():
    if not DATABASE_URL:
        return
    url = make_url(DATABASE_URL)
    db_name = (url.database or "").strip()
    if not db_name.endswith("_test"):
        raise RuntimeError(
            "Refusing to run destructive integration tests. "
            f"Database name must end with '_test' (got {db_name!r})."
        )
    # Extra safety: avoid common non-test names.
    if db_name in {"postgres", "minihr", "rag"}:
        raise RuntimeError("Refusing to run destructive integration tests on a non-test DB.")


async def _reset_schema(conn):
    await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
    await conn.execute(text("CREATE SCHEMA public"))


def _alembic_upgrade_head(db_url: str):
    # Run migrations in a subprocess to avoid mutating process-global alembic state.
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    # Map TEST_DATABASE_URL into the app settings expected by alembic env.py.
    url = make_url(db_url)
    env.update(
        {
            "POSTGRES_USERNAME": url.username or "",
            "POSTGRES_PASSWORD": url.password or "",
            "POSTGRES_HOST": url.host or "localhost",
            "POSTGRES_PORT": str(url.port or 5432),
            "POSTGRES_MAIN_DATABASE": url.database or "",
        }
    )
    cmd = [
        sys.executable,
        "-m",
        "alembic",
        "-c",
        "src/models/db_schemes/mini_hr/alembic.ini",
        "upgrade",
        "head",
    ]
    return subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True)


@pytest_asyncio.fixture
async def migrated_db():
    _validate_test_database()
    # Apply real migrations (not metadata.create_all) so schema/constraints/indexes
    # are verified as migration output.
    result = _alembic_upgrade_head(DATABASE_URL)
    if result.returncode != 0:
        pytest.fail(
            "alembic upgrade head failed\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )

    engine = create_async_engine(DATABASE_URL)
    session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # Seed minimal project/department rows required by FK constraints.
    async with session_factory() as session:
        async with session.begin():
            session.add(Project(project_id=1, project_uuid=uuid.uuid4()))
            session.add(Project(project_id=2, project_uuid=uuid.uuid4()))
            session.add(Department(department_id=1, name="HR", is_active=True))
            session.add(Department(department_id=2, name="Finance", is_active=True))

    try:
        yield session_factory, engine
    finally:
        # Clean up schema so disposable DB is left empty for next run.
        async with engine.begin() as conn:
            await _reset_schema(conn)
        await engine.dispose()


async def _count(session, stmt):
    return (await session.execute(stmt)).scalar_one()


@pytest.mark.asyncio
async def test_migration_0011_creates_conversation_tables_and_constraints(migrated_db):
    session_factory, engine = migrated_db

    async with engine.connect() as conn:
        def inspect_schema(sync_conn):
            insp = inspect(sync_conn)
            tables = set(insp.get_table_names())
            conv_cols = {c["name"]: c for c in insp.get_columns("conversations")}
            msg_cols = {c["name"]: c for c in insp.get_columns("conversation_messages")}
            conv_indexes = {i["name"] for i in insp.get_indexes("conversations")}
            msg_indexes = {i["name"] for i in insp.get_indexes("conversation_messages")}
            msg_checks = {c["name"] for c in insp.get_check_constraints("conversation_messages")}
            conv_fks = insp.get_foreign_keys("conversations")
            msg_fks = insp.get_foreign_keys("conversation_messages")
            conv_pk = insp.get_pk_constraint("conversations")
            msg_pk = insp.get_pk_constraint("conversation_messages")
            return {
                "tables": tables,
                "conv_cols": conv_cols,
                "msg_cols": msg_cols,
                "conv_indexes": conv_indexes,
                "msg_indexes": msg_indexes,
                "msg_checks": msg_checks,
                "conv_fks": conv_fks,
                "msg_fks": msg_fks,
                "conv_pk": conv_pk,
                "msg_pk": msg_pk,
            }

        schema = await conn.run_sync(inspect_schema)

    assert "conversations" in schema["tables"]
    assert "conversation_messages" in schema["tables"]

    # Conversation columns
    assert "conversation_id" in schema["conv_cols"]
    assert "project_id" in schema["conv_cols"]
    assert "department_id" in schema["conv_cols"]
    assert "created_at" in schema["conv_cols"]
    assert "updated_at" in schema["conv_cols"]
    assert schema["conv_cols"]["project_id"]["nullable"] is False
    assert schema["conv_cols"]["department_id"]["nullable"] is False
    assert schema["conv_pk"]["constrained_columns"] == ["conversation_id"]

    # Message columns
    assert set(schema["msg_cols"]) >= {
        "message_id", "conversation_id", "role", "content", "created_at"
    }
    assert schema["msg_cols"]["role"]["nullable"] is False
    assert schema["msg_cols"]["content"]["nullable"] is False
    assert schema["msg_pk"]["constrained_columns"] == ["message_id"]

    # Indexes / constraints
    assert "ix_conversations_project_id" in schema["conv_indexes"]
    assert "ix_conversations_department_id" in schema["conv_indexes"]
    assert "ix_conversation_messages_conversation_message" in schema["msg_indexes"]
    assert "ck_conversation_messages_role" in schema["msg_checks"]

    # Foreign keys
    conv_fk_map = {(fk["referred_table"], tuple(fk["constrained_columns"])): fk for fk in schema["conv_fks"]}
    assert ("projects", ("project_id",)) in conv_fk_map
    assert conv_fk_map[("projects", ("project_id",))].get("options", {}).get("ondelete") == "CASCADE" or conv_fk_map[("projects", ("project_id",))].get("ondelete") == "CASCADE"
    assert ("departments", ("department_id",)) in conv_fk_map

    msg_fk_map = {(fk["referred_table"], tuple(fk["constrained_columns"])): fk for fk in schema["msg_fks"]}
    assert ("conversations", ("conversation_id",)) in msg_fk_map
    msg_fk = msg_fk_map[("conversations", ("conversation_id",))]
    assert msg_fk.get("options", {}).get("ondelete") == "CASCADE" or msg_fk.get("ondelete") == "CASCADE"


@pytest.mark.asyncio
async def test_conversation_model_create_get_append_and_order(migrated_db):
    session_factory, _engine = migrated_db
    model = ConversationModel(session_factory)

    conv = await model.create_conversation(project_id=1, department_id=1)
    assert conv.conversation_id is not None
    assert conv.project_id == 1
    assert conv.department_id == 1

    fetched = await model.get_conversation(conv.conversation_id, project_id=1)
    assert fetched is not None
    assert fetched.conversation_id == conv.conversation_id
    assert fetched.department_id == 1

    # wrong project scope returns None
    assert await model.get_conversation(conv.conversation_id, project_id=2) is None

    await model.append_turn(conv.conversation_id, "hello", "world")
    await model.append_turn(conv.conversation_id, "follow up", "answer")

    messages = await model.get_recent_messages(conv.conversation_id, limit=8)
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert [m["content"] for m in messages] == ["hello", "world", "follow up", "answer"]

    # limit returns most recent N but in chronological order
    recent2 = await model.get_recent_messages(conv.conversation_id, limit=2)
    assert [m["content"] for m in recent2] == ["follow up", "answer"]

    # Persistence across a fresh session/model use is proven by the reads above
    # (each model call opens a new session). Verify explicitly with direct SQL.
    async with session_factory() as session:
        count = await _count(
            session,
            select(func.count()).select_from(ConversationMessage).where(
                ConversationMessage.conversation_id == conv.conversation_id
            ),
        )
    assert count == 4


@pytest.mark.asyncio
async def test_role_constraint_rejects_invalid_role(migrated_db):
    session_factory, _engine = migrated_db
    model = ConversationModel(session_factory)
    conv = await model.create_conversation(project_id=1, department_id=1)

    async with session_factory() as session:
        session.add(
            ConversationMessage(
                conversation_id=conv.conversation_id,
                role="system",  # invalid per DB check constraint
                content="nope",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    # valid roles still work
    async with session_factory() as session:
        session.add_all(
            [
                ConversationMessage(conversation_id=conv.conversation_id, role="user", content="q"),
                ConversationMessage(conversation_id=conv.conversation_id, role="assistant", content="a"),
            ]
        )
        await session.commit()


@pytest.mark.asyncio
async def test_deleting_conversation_cascades_to_messages(migrated_db):
    session_factory, _engine = migrated_db
    model = ConversationModel(session_factory)
    conv = await model.create_conversation(project_id=1, department_id=1)
    await model.append_turn(conv.conversation_id, "q1", "a1")

    async with session_factory() as session:
        async with session.begin():
            obj = await session.get(Conversation, conv.conversation_id)
            assert obj is not None
            await session.delete(obj)

    async with session_factory() as session:
        msg_count = await _count(
            session,
            select(func.count()).select_from(ConversationMessage).where(
                ConversationMessage.conversation_id == conv.conversation_id
            ),
        )
        conv_count = await _count(
            session,
            select(func.count()).select_from(Conversation).where(
                Conversation.conversation_id == conv.conversation_id
            ),
        )
    assert conv_count == 0
    assert msg_count == 0


@pytest.mark.asyncio
async def test_deleting_project_cascades_to_conversations_and_messages(migrated_db):
    session_factory, _engine = migrated_db
    model = ConversationModel(session_factory)
    conv = await model.create_conversation(project_id=1, department_id=1)
    await model.append_turn(conv.conversation_id, "q1", "a1")
    # control row in another project should survive
    other = await model.create_conversation(project_id=2, department_id=1)
    await model.append_turn(other.conversation_id, "q2", "a2")

    async with session_factory() as session:
        async with session.begin():
            project = await session.get(Project, 1)
            assert project is not None
            await session.delete(project)

    async with session_factory() as session:
        p1_conv_count = await _count(
            session,
            select(func.count()).select_from(Conversation).where(Conversation.project_id == 1),
        )
        p1_msg_count = await _count(
            session,
            select(func.count()).select_from(ConversationMessage).where(
                ConversationMessage.conversation_id == conv.conversation_id
            ),
        )
        p2_conv_count = await _count(
            session,
            select(func.count()).select_from(Conversation).where(Conversation.project_id == 2),
        )
        p2_msg_count = await _count(
            session,
            select(func.count()).select_from(ConversationMessage).where(
                ConversationMessage.conversation_id == other.conversation_id
            ),
        )

    assert p1_conv_count == 0
    assert p1_msg_count == 0
    assert p2_conv_count == 1
    assert p2_msg_count == 2


@pytest.mark.asyncio
async def test_message_order_is_stable_by_message_id(migrated_db):
    session_factory, _engine = migrated_db
    model = ConversationModel(session_factory)
    conv = await model.create_conversation(project_id=1, department_id=1)
    # Insert multiple messages directly to ensure IDs define order.
    async with session_factory() as session:
        async with session.begin():
            session.add_all(
                [
                    ConversationMessage(conversation_id=conv.conversation_id, role="user", content="first"),
                    ConversationMessage(conversation_id=conv.conversation_id, role="assistant", content="second"),
                    ConversationMessage(conversation_id=conv.conversation_id, role="user", content="third"),
                ]
            )

    messages = await model.get_recent_messages(conv.conversation_id, limit=10)
    assert [m["content"] for m in messages] == ["first", "second", "third"]

    async with session_factory() as session:
        rows = (await session.execute(
            select(ConversationMessage.message_id).where(
                ConversationMessage.conversation_id == conv.conversation_id
            ).order_by(ConversationMessage.message_id.asc())
        )).scalars().all()
    assert list(rows) == sorted(rows)
    assert len(set(rows)) == 3
