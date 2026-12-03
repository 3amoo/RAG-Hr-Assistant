from types import SimpleNamespace

from sqlalchemy import Column, MetaData, PrimaryKeyConstraint, String, Table, create_engine, inspect, text

from models.db_schemes.mini_hr.alembic.version_num_guard import (
    VERSION_NUM_LENGTH,
    ensure_version_num_capacity,
)


class _StaticOutputImpl:
    def __init__(self):
        self.lines = []

    def static_output(self, text_):
        self.lines.append(text_)


def _make_migration_context(*, as_sql=False, dialect=None, connection=None, version_table="alembic_version", version_table_schema=None, version_table_pk=True):
    return SimpleNamespace(
        as_sql=as_sql,
        dialect=dialect,
        impl=_StaticOutputImpl(),
        connection=connection,
        version_table=version_table,
        version_table_schema=version_table_schema,
        version_table_pk=version_table_pk,
        _version=None,
    )


def _version_table_ddl(engine, table_name="alembic_version", schema=None, length=32, pk=True):
    metadata = MetaData()
    args = [Column("version_num", String(length), nullable=False)]
    if pk:
        from sqlalchemy import PrimaryKeyConstraint

        args.append(PrimaryKeyConstraint("version_num", name=f"{table_name}_pkc"))
    Table(table_name, metadata, *args, schema=schema)
    metadata.create_all(engine)


def test_fresh_database_creates_wide_version_table():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        ctx = _make_migration_context(connection=conn, dialect=conn.dialect)

        ensure_version_num_capacity(ctx)

        inspector = inspect(conn)
        assert inspector.has_table("alembic_version")
        cols = inspector.get_columns("alembic_version")
        version_col = next(c for c in cols if c["name"] == "version_num")
        assert version_col["type"].length == VERSION_NUM_LENGTH
        pk = inspector.get_pk_constraint("alembic_version")
        assert pk["constrained_columns"] == ["version_num"]


class _FakeInspector:
    def __init__(self, *, has_table=True, columns=None):
        self._has_table = has_table
        self._columns = columns or []

    def has_table(self, table_name, schema=None):
        return self._has_table

    def get_columns(self, table_name, schema=None):
        return self._columns


class _FakeBind:
    def __init__(self, dialect, inspector):
        self.dialect = dialect
        self._inspector = inspector
        self.executed = []

    def exec_driver_sql(self, sql):
        self.executed.append(sql)


def test_existing_varchar32_is_widened(monkeypatch):
    from sqlalchemy.dialects import postgresql

    dialect = postgresql.dialect()
    inspector = _FakeInspector(
        has_table=True,
        columns=[{"name": "version_num", "type": String(32)}],
    )
    bind = _FakeBind(dialect, inspector)
    monkeypatch.setattr(
        "models.db_schemes.mini_hr.alembic.version_num_guard.sa_inspect",
        lambda _bind: inspector,
    )
    ctx = _make_migration_context(connection=bind, dialect=dialect)

    ensure_version_num_capacity(ctx)

    assert bind.executed == [
        'ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)'
    ]

    # Simulate already-widened state on subsequent call.
    inspector._columns = [{"name": "version_num", "type": String(64)}]
    ensure_version_num_capacity(ctx)
    assert bind.executed == [
        'ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)'
    ]


def test_existing_varchar64_is_unchanged():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        _version_table_ddl(engine, length=64)
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('0003_departments')"))
        ctx = _make_migration_context(connection=conn, dialect=conn.dialect)

        ensure_version_num_capacity(ctx)

        version_col = next(
            c for c in inspect(conn).get_columns("alembic_version") if c["name"] == "version_num"
        )
        assert version_col["type"].length == VERSION_NUM_LENGTH
        value = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert value == "0003_departments"


def test_offline_sql_emits_widen_and_uses_wide_version_model():
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        dialect = conn.dialect
    ctx = _make_migration_context(as_sql=True, dialect=dialect)

    ensure_version_num_capacity(ctx)

    assert ctx.impl.lines == [
        "ALTER TABLE IF EXISTS alembic_version ALTER COLUMN version_num TYPE VARCHAR(64);"
    ]
    assert ctx._version is not None
    assert ctx._version.c.version_num.type.length == VERSION_NUM_LENGTH
    pk_cols = [c.name for c in ctx._version.primary_key.columns]
    assert pk_cols == ["version_num"]


def test_offline_sql_respects_configured_table_and_schema():
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        dialect = conn.dialect
    ctx = _make_migration_context(
        as_sql=True,
        dialect=dialect,
        version_table="alembic_version_custom",
        version_table_schema="ops",
        version_table_pk=True,
    )

    ensure_version_num_capacity(ctx)

    expected = "ALTER TABLE IF EXISTS ops.alembic_version_custom ALTER COLUMN version_num TYPE VARCHAR(64);"
    # SQLite preparer may not quote the same as Postgres, but should include names.
    assert len(ctx.impl.lines) == 1
    assert "alembic_version_custom" in ctx.impl.lines[0]
    assert "ops" in ctx.impl.lines[0]
    assert "VARCHAR(64)" in ctx.impl.lines[0]
    assert ctx._version.name == "alembic_version_custom"
    assert ctx._version.schema == "ops"