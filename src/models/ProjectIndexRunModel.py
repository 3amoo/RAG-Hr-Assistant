# ======================================================
# Import Libs
# ======================================================

import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, update, and_, or_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from .BaseDataModel import BaseDataModel
from .db_schemes import ProjectIndexRun, ProjectIndexGeneration
# ======================================================
# Func.
# ======================================================
# - ProjectIndexRunModel — data access for indexing runs / project lock
# ======================================================

class ProjectIndexRunModel(BaseDataModel):

    ACTIVE_STATUSES = ("PENDING", "PROCESSING")

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)

    @classmethod
    async def create_instance(cls, db_client: object):
        return cls(db_client)


    async def create_run_with_new_generation(
        self,
        run_id,
        project_id: int,
        do_reset: int = 0,
        celery_task_id: str = None,
        task_args: dict = None,
    ):
        """Atomically create a PENDING generation + PENDING run.

        Returns (run, generation, created, conflict).
        - created=True: new run+generation created, project lock acquired
        - created=False, conflict=False: same run_id already exists (idempotent replay)
        - created=False, conflict=True: another active run holds project lock
        """
        if isinstance(run_id, str):
            run_id = uuid.UUID(run_id)

        generation_id = uuid.uuid4()
        now = datetime.now(timezone.utc)

        async with self.db_client() as session:
            try:
                async with session.begin():
                    generation = ProjectIndexGeneration(
                        generation_id=generation_id,
                        project_id=project_id,
                        status="PENDING",
                        created_at=now,
                    )
                    session.add(generation)
                    await session.flush()  # gets generation_id/FK visible in tx

                    run = ProjectIndexRun(
                        run_id=run_id,
                        project_id=project_id,
                        generation_id=generation_id,
                        celery_task_id=celery_task_id,
                        status="PENDING",
                        do_reset=int(do_reset or 0),
                        task_args=task_args,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(run)
                    await session.flush()
                    await session.refresh(run)
                    await session.refresh(generation)

                return run, generation, True, False

            except IntegrityError:
                # session.begin() rolled back: generation was NOT persisted.
                pass

        # Find out why: same run_id replay, or active-project lock conflict?
        async with self.db_client() as session:
            existing_run = (
                await session.execute(
                    select(ProjectIndexRun).where(ProjectIndexRun.run_id == run_id)
                )
            ).scalar_one_or_none()

            if existing_run is not None:
                existing_gen = None
                if existing_run.generation_id:
                    existing_gen = (
                        await session.execute(
                            select(ProjectIndexGeneration).where(
                                ProjectIndexGeneration.generation_id == existing_run.generation_id
                            )
                        )
                    ).scalar_one_or_none()
                return existing_run, existing_gen, False, False

        return None, None, False, True


    async def create_or_get_run(
        self,
        run_id,
        project_id: int,
        do_reset: int = 0,
        generation_id=None,
        celery_task_id: str = None,
        task_args: dict = None,
    ):
        """Create run idempotently by run_id.

        Returns (run, created, conflict).
        - same run_id already exists => (existing, False, False)
        - active project lock conflict => (None, False, True)
        """
        if isinstance(run_id, str):
            run_id = uuid.UUID(run_id)
        if isinstance(generation_id, str):
            generation_id = uuid.UUID(generation_id)

        now = datetime.now(timezone.utc)
        values = {
            "run_id": run_id,
            "project_id": project_id,
            "generation_id": generation_id,
            "celery_task_id": celery_task_id,
            "status": "PENDING",
            "do_reset": int(do_reset or 0),
            "task_args": task_args,
            "created_at": now,
            "updated_at": now,
        }

        async with self.db_client() as session:
            try:
                stmt = (
                    pg_insert(ProjectIndexRun)
                    .values(**values)
                    .on_conflict_do_nothing(index_elements=[ProjectIndexRun.run_id])
                    .returning(ProjectIndexRun)
                )
                result = await session.execute(stmt)
                run = result.scalar_one_or_none()
                if run is not None:
                    await session.commit()
                    return run, True, False

                # run_id exists already: idempotent replay.
                existing = (
                    await session.execute(
                        select(ProjectIndexRun).where(ProjectIndexRun.run_id == run_id)
                    )
                ).scalar_one_or_none()
                await session.commit()
                return existing, False, False

            except IntegrityError:
                await session.rollback()
                # Could be active-project lock conflict (uq_project_index_runs_active_project)
                # or another integrity issue. Check if same run exists first.
                existing = (
                    await session.execute(
                        select(ProjectIndexRun).where(ProjectIndexRun.run_id == run_id)
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return existing, False, False
                return None, False, True

    async def get_run(self, run_id):
        if isinstance(run_id, str):
            run_id = uuid.UUID(run_id)
        async with self.db_client() as session:
            result = await session.execute(
                select(ProjectIndexRun).where(ProjectIndexRun.run_id == run_id)
            )
            return result.scalar_one_or_none()

    async def claim_run(self, run_id, celery_task_id: str = None, stale_after_seconds: int = 600):
        """Claim PENDING run for processing. Returns claimed run or None."""
        if isinstance(run_id, str):
            run_id = uuid.UUID(run_id)
        now = datetime.now(timezone.utc)

        
        async with self.db_client() as session:
            async with session.begin():
                stale_before = now - timedelta(seconds=stale_after_seconds)
                stmt = (
                    update(ProjectIndexRun)
                    .where(ProjectIndexRun.run_id == run_id)
                    .where(
                        or_(
                            ProjectIndexRun.status.in_(["PENDING", "FAILED"]),
                            and_(
                                ProjectIndexRun.status == "PROCESSING",
                                func.coalesce(ProjectIndexRun.heartbeat_at, ProjectIndexRun.started_at, ProjectIndexRun.created_at) <= stale_before,
                            ),
                        )
                    )
                    .values(
                        status="PROCESSING",
                        celery_task_id=celery_task_id,
                        started_at=now,
                        heartbeat_at=now,
                        updated_at=now,
                        completed_at=None,
                        error=None,
                        result=None,
                    )
                    .returning(ProjectIndexRun)
                )
                result = await session.execute(stmt)
                return result.scalar_one_or_none()

    async def heartbeat(self, run_id):
        if isinstance(run_id, str):
            run_id = uuid.UUID(run_id)
        now = datetime.now(timezone.utc)
        async with self.db_client() as session:
            async with session.begin():
                await session.execute(
                    update(ProjectIndexRun)
                    .where(ProjectIndexRun.run_id == run_id)
                    .values(heartbeat_at=now, updated_at=now)
                )

    async def complete_run(self, run_id, result: dict = None):
        if isinstance(run_id, str):
            run_id = uuid.UUID(run_id)
        now = datetime.now(timezone.utc)
        async with self.db_client() as session:
            async with session.begin():
                await session.execute(
                    update(ProjectIndexRun)
                    .where(ProjectIndexRun.run_id == run_id)
                    .values(
                        status="COMPLETED",
                        result=result,
                        completed_at=now,
                        updated_at=now,
                    )
                )

    async def fail_run(self, run_id, error: str = None, result: dict = None):
        if isinstance(run_id, str):
            run_id = uuid.UUID(run_id)
        now = datetime.now(timezone.utc)
        async with self.db_client() as session:
            async with session.begin():
                await session.execute(
                    update(ProjectIndexRun)
                    .where(ProjectIndexRun.run_id == run_id)
                    .values(
                        status="FAILED",
                        error=(error or "")[:2000],
                        result=result,
                        completed_at=now,
                        updated_at=now,
                    )
                )