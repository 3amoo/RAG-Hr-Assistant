import pytest

from models.DepartmentModel import DepartmentModel
from models.db_schemes import Asset, Department


class _Result:
    def __init__(self, scalar=None, rowcount=0):
        self._scalar = scalar
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._scalar


class _Begin:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *args):
        return False


class _Session:
    def __init__(self, result):
        self.result = result
        self.executed = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def begin(self):
        return _Begin(self)

    async def execute(self, stmt, params=None):
        self.executed.append((str(stmt), params))
        return self.result


class _DbClient:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


def test_department_schema_has_soft_delete_and_asset_fk():
    deleted_at = Department.__table__.c.deleted_at
    department_id = Asset.__table__.c.department_id

    assert deleted_at.nullable is True
    assert department_id.nullable is True

    department_fks = [
        fk for fk in Asset.__table__.foreign_keys if fk.parent.name == "department_id"
    ]
    assert len(department_fks) == 1

    fk = department_fks[0]
    assert fk.column.table.name == "departments"
    assert fk.column.name == "department_id"
    assert fk.ondelete is None

    index_names = {index.name for index in Asset.__table__.indexes}
    assert "ix_asset_department_id" in index_names

    assert Department.assets.property.back_populates == "department"
    assert Asset.department.property.back_populates == "assets"


@pytest.mark.asyncio
async def test_is_department_assignable_checks_active_department_only():
    session = _Session(_Result(scalar=1))
    model = DepartmentModel(_DbClient(session))

    assignable = await model.is_department_assignable(7)

    assert assignable is True
    sql, params = session.executed[0]
    normalized = " ".join(sql.lower().split())
    assert "from departments" in normalized
    assert "where department_id = :department_id" in normalized
    assert "and deleted_at is null" in normalized
    assert params == {"department_id": 7}


@pytest.mark.asyncio
async def test_soft_delete_department_updates_only_deleted_at():
    session = _Session(_Result(rowcount=1))
    model = DepartmentModel(_DbClient(session))

    deleted = await model.soft_delete_department(7)

    assert deleted is True
    assert len(session.executed) == 1

    sql, params = session.executed[0]
    normalized = " ".join(sql.lower().split())
    assert normalized.startswith("update departments")
    assert "set deleted_at = now()" in normalized
    assert "where department_id = :department_id" in normalized
    assert "and deleted_at is null" in normalized
    assert "update assets" not in normalized
    assert "delete from" not in normalized
    assert params == {"department_id": 7}


@pytest.mark.asyncio
async def test_soft_delete_department_returns_false_when_not_active():
    session = _Session(_Result(rowcount=0))
    model = DepartmentModel(_DbClient(session))

    deleted = await model.soft_delete_department(999)

    assert deleted is False