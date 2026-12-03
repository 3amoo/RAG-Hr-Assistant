import pytest

from models.ProjectModel import ProjectModel


class _Result:
    def __init__(self, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows or []

    def scalar_one(self):
        return self._scalar

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _Session:
    def __init__(self, total=0):
        self.total = total
        self.executed = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def execute(self, stmt):
        self.executed.append(str(stmt))
        if "count" in str(stmt).lower():
            return _Result(scalar=self.total)
        return _Result(rows=[])


class _DbClient:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


@pytest.mark.asyncio
async def test_get_all_projects_computes_total_pages():
    session = _Session(total=25)

    projects, total_pages = await ProjectModel(_DbClient(session)).get_all_projects(
        page=1, page_size=10
    )

    assert projects == []
    assert total_pages == 3
    assert len(session.executed) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"page": 1, "page_size": 0}, "page_size must be at least 1"),
        ({"page": 0, "page_size": 10}, "page must be at least 1"),
    ],
)
async def test_get_all_projects_rejects_invalid_pagination(kwargs, message):
    session = _Session(total=5)

    with pytest.raises(ValueError, match=message):
        await ProjectModel(_DbClient(session)).get_all_projects(**kwargs)

    assert session.executed == []