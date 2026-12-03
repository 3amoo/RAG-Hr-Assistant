# ======================================================
# Import Libs
# ======================================================

import asyncio
import logging
import uuid
from tqdm.auto import tqdm
from datetime import datetime, timezone

from celery_app import celery_app, get_setup_utils
from controllers import NLPController
from models import ResponseSignal
from models.ChunkModel import ChunkModel
from models.ProjectModel import ProjectModel

logger = logging.getLogger(__name__)

# ======================================================
# Func.
# ======================================================
# - index_data_content — Celery task entrypoint for vector indexing
# - _index_data_content — claim and execute indexing idempotently
# ======================================================

@celery_app.task(
    bind=True,
    name="tasks.data_indexing.index_data_content",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 3, "countdown": 60},
)
def index_data_content(self, project_id: int, do_reset: int,
                       run_id: str = None, generation_id: str = None):
    return asyncio.run(_index_data_content(self, project_id, do_reset, run_id, generation_id))


async def _index_data_content(task_instance, project_id: int, do_reset: int,
                              run_id: str = None, generation_id: str = None):
    db_engine, vectordb_client = None, None
    run_model = None
    generation_model = None

    try:
        (
            db_engine, db_client,
            _llm_provider_factory, _vectordb_provider_factory,
            generation_client, embedding_client, vectordb_client, template_parser,
        ) = await get_setup_utils()

        from models.ProjectIndexRunModel import ProjectIndexRunModel
        from models.ProjectIndexGenerationModel import ProjectIndexGenerationModel

        run_model = await ProjectIndexRunModel.create_instance(db_client=db_client)
        generation_model = await ProjectIndexGenerationModel.create_instance(db_client=db_client)

        if not run_id:
            raise Exception("index_data_content requires run_id")

        run = await run_model.get_run(run_id)
        if not run:
            raise Exception(f"No indexing run found for run_id: {run_id}")

        if run.status == "COMPLETED":
            return run.result or {
                "signal": ResponseSignal.INSERT_INTO_VECTORDB_SUCCESS.value,
                "run_id": str(run.run_id),
                "idempotent": True,
            }

        if run.status == "FAILED":
            pass

        claimed_run = await run_model.claim_run(run_id, celery_task_id=task_instance.request.id)
        if not claimed_run:
            latest = await run_model.get_run(run_id)
            if latest and latest.status == "COMPLETED":
                return latest.result
            return {
                "signal": ResponseSignal.INDEXING_RUN_CONFLICT.value,
                "run_id": str(run_id),
                "status": latest.status if latest else "unknown",
            }

        generation_id = generation_id or (str(run.generation_id) if run.generation_id else None)
        if not generation_id:
            raise Exception(f"No generation_id for indexing run: {run_id}")

        await generation_model.set_status(generation_id, "BUILDING")

        project_model = await ProjectModel.create_instance(db_client=db_client)
        chunk_model = await ChunkModel.create_instance(db_client=db_client)

        project = await project_model.get_project_or_create_one(project_id=project_id)
        if not project:
            await run_model.fail_run(run_id, error="project_not_found")
            await generation_model.set_status(
                generation_id, "FAILED", completed_at=datetime.now(timezone.utc)
            )
            task_instance.update_state(
                state="FAILURE",
                meta={"signal": ResponseSignal.PROJECT_NOT_FOUND_ERROR.value},
            )
            raise Exception(f"No project found for project_id: {project_id}")

        nlp_controller = NLPController(
            vectordb_client=vectordb_client,
            generation_client=generation_client,
            embedding_client=embedding_client,
            template_parser=template_parser,
        )

        collection_name = nlp_controller.create_collection_name(project_id=project.project_id)
        # A9.5: do_reset should become staging-generation reset, not destructive table drop.
        # For now, keep create_collection for schema existence; avoid destructive reset path.
        _ = await vectordb_client.create_collection(
            collection_name=collection_name,
            embedding_size=embedding_client.embedding_size,
            do_reset=False,
        )
        pbar = None
        inserted_items_count = 0
        last_chunk_order = None
        last_chunk_id = None

        try:
            total_chunks_count = await chunk_model.get_total_chunks_count(
                project_id=project.project_id
            )
            pbar = tqdm(total=total_chunks_count, desc="Vector Indexing", position=0)

            while True:
                page_chunks = await chunk_model.get_project_chunks(
                    project_id=project.project_id,
                    page_size=50,
                    last_chunk_order=last_chunk_order,
                    last_chunk_id=last_chunk_id,
                )
                if not page_chunks:
                    break

                chunks_ids = [chunk.chunk_id for chunk in page_chunks]

                is_inserted = await nlp_controller.index_into_vector_db(
                    project=project,
                    chunks=page_chunks,
                    chunks_ids=chunks_ids,
                    generation_id=generation_id,
                )

                if not is_inserted:
                    await run_model.fail_run(run_id, error="insert_failed")
                    await generation_model.set_status(
                        generation_id, "FAILED", completed_at=datetime.now(timezone.utc)
                    )
                    task_instance.update_state(
                        state="FAILURE",
                        meta={"signal": ResponseSignal.INSERT_INTO_VECTORDB_ERROR.value},
                    )
                    raise Exception(f"Can not insert into vectorDB | project_id: {project_id}")

                last = page_chunks[-1]
                last_chunk_order = last.chunk_order
                last_chunk_id = last.chunk_id

                await run_model.heartbeat(run_id)
                pbar.update(len(page_chunks))
                inserted_items_count += len(page_chunks)
        finally:
            if pbar is not None:
                pbar.close()

        old_generation_id = await generation_model.activate_generation(
            project_id=project.project_id,
            generation_id=generation_id,
        )

        try:
            if old_generation_id and old_generation_id != uuid.UUID(str(generation_id)):
                await nlp_controller.delete_generation_vectors(
                    project=project,
                    generation_id=str(old_generation_id),
                )
        except Exception:
            logger.warning("Old generation cleanup failed", exc_info=True)

        result = {
            "signal": ResponseSignal.INSERT_INTO_VECTORDB_SUCCESS.value,
            "inserted_items_count": inserted_items_count,
            "run_id": str(run_id),
            "generation_id": str(generation_id),
        }
        await run_model.complete_run(run_id, result=result)

        task_instance.update_state(state="SUCCESS", meta={"signal": ResponseSignal.INSERT_INTO_VECTORDB_SUCCESS.value})
        return result

    
    except Exception as e:
        logger.exception("Task failed")
        if run_model and run_id:
            try:
                await run_model.fail_run(run_id, error=str(e))
            except Exception:
                logger.exception("Failed to mark indexing run as failed")
        if generation_model and generation_id:
            try:
                await generation_model.set_status(
                    generation_id, "FAILED", completed_at=datetime.now(timezone.utc)
                )
            except Exception:
                logger.exception("Failed to mark generation as failed")
        raise
    finally:
        try:
            if db_engine:
                await db_engine.dispose()
        except Exception:
            logger.exception("Failed to dispose database engine during cleanup")

        try:
            if vectordb_client:
                await vectordb_client.disconnect()
        except Exception:
            logger.exception("Failed to disconnect vector DB client during cleanup")


