# ======================================================
# Import Libs
# ======================================================

import uuid
from datetime import datetime, timezone
from sqlalchemy import select, update
from .BaseDataModel import BaseDataModel
from .db_schemes import Project, ProjectIndexGeneration

# ======================================================
# Func.
# ======================================================
# - ProjectIndexGenerationModel — data access for project index generations
# ======================================================

class ProjectIndexGenerationModel(BaseDataModel):

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)

    @classmethod
    async def create_instance(cls, db_client: object):
        return cls(db_client)

    async def create_generation(self, project_id: int, status: str = "PENDING"):
        async with self.db_client() as session:
            async with session.begin():
                generation = ProjectIndexGeneration(
                    generation_id=uuid.uuid4(),
                    project_id=project_id,
                    status=status,
                )
                session.add(generation)
                await session.flush()
                await session.refresh(generation)
                return generation

    async def get_generation(self, generation_id):
        async with self.db_client() as session:
            result = await session.execute(
                select(ProjectIndexGeneration).where(
                    ProjectIndexGeneration.generation_id == generation_id
                )
            )
            return result.scalar_one_or_none()



    async def set_status(self, generation_id, status: str, **timestamps):
        if isinstance(generation_id, str):
            generation_id = uuid.UUID(generation_id)
        values = {"status": status, **timestamps}
        values.setdefault("updated_at", datetime.now(timezone.utc))
        async with self.db_client() as session:
            async with session.begin():
                await session.execute(
                    update(ProjectIndexGeneration)
                    .where(ProjectIndexGeneration.generation_id == generation_id)
                    .values(**values)
                )



    async def activate_generation(self, project_id: int, generation_id):
        """Atomically switch project's active generation.

        Returns old_generation_id (or None).
        """
        if isinstance(generation_id, str):
            generation_id = uuid.UUID(generation_id)

        now = datetime.now(timezone.utc)

        async with self.db_client() as session:
            async with session.begin():
                project = (
                    await session.execute(
                        select(Project)
                        .where(Project.project_id == project_id)
                        .with_for_update()
                    )
                ).scalar_one()

                old_generation_id = project.active_generation_id

                if old_generation_id and old_generation_id != generation_id:
                    await session.execute(
                        update(ProjectIndexGeneration)
                        .where(ProjectIndexGeneration.generation_id == old_generation_id)
                        .values(status="SUPERSEDED", updated_at=now)
                    )

                await session.execute(
                    update(ProjectIndexGeneration)
                    .where(ProjectIndexGeneration.generation_id == generation_id)
                    .values(status="ACTIVE", activated_at=now, updated_at=now, completed_at=now)
                )

                project.active_generation_id = generation_id

        return old_generation_id