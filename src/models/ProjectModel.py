# ======================================================
# Import Libs
# ======================================================

from sqlalchemy import func
from sqlalchemy.future import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
import uuid

from .BaseDataModel import BaseDataModel
from .db_schemes import Project

# ======================================================
# Func.
# ======================================================
# - ProjectModel — data access for projects
#   - __init__ — initialize instance state and dependencies
#   - create_instance — build a DAO bound to the current DB session
#   - create_project — persist a new project
#   - get_project_or_create_one — fetch or lazily create a project
#   - get_all_projects — list all projects
# ======================================================

class ProjectModel(BaseDataModel):

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)

    @classmethod
    async def create_instance(cls, db_client: object):
        return cls(db_client)

    async def create_project(self, project: Project):
        async with self.db_client() as session:
            session.add(project)
            await session.commit()
            await session.refresh(project)

        return project

    async def get_project_or_create_one(self, project_id: int):
        async with self.db_client() as session:
            async with session.begin():
                stmt = (
                    pg_insert(Project)
                    .values(project_id=project_id, project_uuid=uuid.uuid4())
                    .on_conflict_do_nothing(index_elements=[Project.project_id])
                    .returning(Project)
                )
                result = await session.execute(stmt)
                project = result.scalar_one_or_none()

                if project is None:
                    result = await session.execute(
                        select(Project).where(Project.project_id == project_id)
                    )
                    project = result.scalar_one()

        return project

    async def get_all_projects(self, page: int = 1, page_size: int = 10):
        if page < 1:
            raise ValueError("page must be at least 1")
        if page_size < 1:
            raise ValueError("page_size must be at least 1")

        async with self.db_client() as session:
            total_documents = await session.execute(select(func.count(Project.project_id)))
            total_documents = total_documents.scalar_one()

            total_pages = total_documents // page_size
            if total_documents % page_size > 0:
                total_pages += 1

            query = select(Project).offset((page - 1) * page_size).limit(page_size)
            projects = await session.execute(query)
            projects = projects.scalars().all()

        return projects, total_pages
