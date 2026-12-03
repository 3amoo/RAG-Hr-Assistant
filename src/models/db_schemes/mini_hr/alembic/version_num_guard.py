"""Ensure Alembic version_num column can store long revision IDs.

Alembic 1.20 creates ``alembic_version.version_num`` as ``VARCHAR(32)`` by
default. This project uses revision IDs longer than 32 characters, so fresh and
existing databases need a wider column before Alembic stamps revisions.
"""

from sqlalchemy import Column, MetaData, PrimaryKeyConstraint, String, Table
from sqlalchemy import inspect as sa_inspect

VERSION_NUM_LENGTH = 64
DEFAULT_VERSION_TABLE = "alembic_version"
DEFAULT_VERSION_TABLE_PK = True


def _version_table_config(migration_context):
    version_table = getattr(migration_context, "version_table", DEFAULT_VERSION_TABLE)
    version_table_schema = getattr(migration_context, "version_table_schema", None)
    version_table_pk = getattr(
        migration_context, "version_table_pk", DEFAULT_VERSION_TABLE_PK
    )
    return version_table, version_table_schema, version_table_pk


def _qualified_version_table(version_table, version_table_schema, dialect=None):
    if dialect is not None:
        preparer = dialect.identifier_preparer
        table = preparer.quote(version_table)
        if version_table_schema:
            return f"{preparer.quote(version_table_schema)}.{table}"
        return table

    if version_table_schema:
        return f"{version_table_schema}.{version_table}"
    return version_table


def build_version_table(version_table, version_table_schema, version_table_pk):
    table = Table(
        version_table,
        MetaData(),
        Column("version_num", String(VERSION_NUM_LENGTH), nullable=False),
        schema=version_table_schema,
    )
    if version_table_pk:
        table.append_constraint(
            PrimaryKeyConstraint("version_num", name=f"{version_table}_pkc")
        )
    return table


def ensure_version_num_capacity(migration_context) -> None:
    """Widen or precreate the Alembic version table for long revision IDs.

    The function is idempotent and preserves Alembic's configured table name,
    schema, and primary-key behavior.
    """
    version_table, version_table_schema, version_table_pk = _version_table_config(
        migration_context
    )

    if migration_context.as_sql:
        qualified = _qualified_version_table(
            version_table,
            version_table_schema,
            dialect=migration_context.dialect,
        )
        migration_context.impl.static_output(
            f"ALTER TABLE IF EXISTS {qualified} "
            f"ALTER COLUMN version_num TYPE VARCHAR({VERSION_NUM_LENGTH});"
        )
        # Alembic 1.20 emits offline CREATE TABLE from its internal version
        # model (_version). There is no public setter/API to replace it, so we
        # assign a structurally compatible Table with VARCHAR(64) to avoid
        # emitting VARCHAR(32) for fresh-database SQL generation.
        migration_context._version = build_version_table(
            version_table, version_table_schema, version_table_pk
        )
        return

    bind = migration_context.connection
    assert bind is not None
    inspector = sa_inspect(bind)

    if not inspector.has_table(version_table, schema=version_table_schema):
        version_table_obj = build_version_table(
            version_table, version_table_schema, version_table_pk
        )
        version_table_obj.create(bind=bind, checkfirst=True)
        return

    columns = inspector.get_columns(version_table, schema=version_table_schema)
    version_num_column = next(
        (column for column in columns if column["name"] == "version_num"), None
    )
    if version_num_column is None:
        return

    current_length = getattr(version_num_column["type"], "length", None)
    if current_length is not None and current_length < VERSION_NUM_LENGTH:
        qualified = _qualified_version_table(
            version_table, version_table_schema, dialect=bind.dialect
        )
        bind.exec_driver_sql(
            f"ALTER TABLE {qualified} "
            f"ALTER COLUMN version_num TYPE VARCHAR({VERSION_NUM_LENGTH})"
        )
