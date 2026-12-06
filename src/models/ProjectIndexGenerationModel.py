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



    async def activate_generation(self, project_id: int, generation_id, replacement_batch_id=None):
        """Atomically switch project's active generation.

        If replacement_batch_id is provided (safe reset flow), retire the current
        chunk set and promote the staged batch in the SAME transaction as the
        generation switch. Returns old_generation_id (or None).
        """
        if isinstance(generation_id, str):
            generation_id = uuid.UUID(generation_id)
        if isinstance(replacement_batch_id, str):
            replacement_batch_id = uuid.UUID(replacement_batch_id)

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

                # Safe reset: retire current rows and promote staged batch atomically
                # with the generation switch. Only when a replacement_batch_id is given.
                if replacement_batch_id is not None:
                    from .db_schemes import DataChunk
                    await session.execute(
                        update(DataChunk)
                        .where(
                            DataChunk.chunk_project_id == project_id,
                            DataChunk.chunk_batch_id.is_(None),
                            DataChunk.chunk_retired_at.is_(None),
                        )
                        .values(chunk_retired_at=now)
                    )
                    await session.execute(
                        update(DataChunk)
                        .where(
                            DataChunk.chunk_project_id == project_id,
                            DataChunk.chunk_batch_id == replacement_batch_id,
                            DataChunk.chunk_retired_at.is_(None),
                        )
                        .values(chunk_batch_id=None)
                    )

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