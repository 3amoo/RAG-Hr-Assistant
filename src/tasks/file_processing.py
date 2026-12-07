# ======================================================
# Import Libs
# ======================================================

import asyncio
import logging
import uuid

from celery_app import celery_app, get_setup_utils
from controllers import NLPController, ProcessController
from helpers.config import get_settings
from models import ResponseSignal
from models.AssetModel import AssetModel
from models.ChunkModel import ChunkModel
from models.ProjectModel import ProjectModel
from models.db_schemes import DataChunk
from models.enums.AssetTypeEnum import AssetTypeEnum
from utils.idempotency_manager import IdempotencyManager
from utils.chunk_hash import compute_chunk_hash

# ======================================================
# Func.
# ======================================================
# - process_project_files — Celery task entrypoint for file processing
# - _process_project_files — claim and execute processing idempotently
# ======================================================

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="tasks.file_processing.process_project_files",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 3, "countdown": 60},
)
def process_project_files(self, project_id: int, file_id: str,
                          chunk_size: int, overlap_size: int, do_reset: int,
                          index_batch_id=None):
    return asyncio.run(
        _process_project_files(
            self, project_id, file_id, chunk_size, overlap_size, do_reset, index_batch_id
        )
    )


async def _process_project_files(task_instance, project_id: int, file_id: str,
                                 chunk_size: int, overlap_size: int, do_reset: int,
                                 index_batch_id=None):
    db_engine, vectordb_client = None, None
    task_record = None
    idempotency_manager = None

    try:
        (
            db_engine,
            db_client,
            generation_client,
            embedding_client,
            vectordb_client,
            template_parser,
        ) = await get_setup_utils()

        idempotency_manager = IdempotencyManager(db_client, db_engine)
        settings = get_settings()

        task_name = "tasks.file_processing.process_project_files"
        task_args = {
            "project_id": project_id,
            "file_id": file_id,
            "chunk_size": chunk_size,
            "overlap_size": overlap_size,
            "do_reset": do_reset,
            "index_batch_id": str(index_batch_id) if index_batch_id else None,
        }

        task_record, claimed = await idempotency_manager.claim_task(
            task_name=task_name,
            task_args=task_args,
            celery_task_id=task_instance.request.id,
            task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
        )

        if not claimed:
            logger.warning(
                "Skipping duplicate task | existing status: %s",
                task_record.status if task_record else "unknown",
            )
            return task_record.result if task_record else None

        await idempotency_manager.update_task_status(
            execution_id=task_record.execution_id, status="STARTED"
        )

        project_model = await ProjectModel.create_instance(db_client=db_client)
        project = await project_model.get_project_or_create_one(project_id=project_id)

        nlp_controller = NLPController(
            vectordb_client=vectordb_client,
            generation_client=generation_client,
            embedding_client=embedding_client,
            template_parser=template_parser,
        )

        asset_model = await AssetModel.create_instance(db_client=db_client)

        # A reset is full-project only. The route/schema also reject this combo,
        # but keep a defensive check here because tasks can be called directly.
        if int(do_reset or 0) == 1 and file_id:
            raise ValueError("A project reset cannot be combined with a specific file_id.")

        if file_id:
            asset_record = await asset_model.get_asset_record(
                asset_project_id=project.project_id, asset_name=file_id
            )
            if asset_record is None:
                task_instance.update_state(
                    state="FAILURE",
                    meta={"signal": ResponseSignal.FILE_ID_ERROR.value},
                )
                await idempotency_manager.update_task_status(
                    execution_id=task_record.execution_id,
                    status="FAILURE",
                    result={"signal": ResponseSignal.FILE_ID_ERROR.value},
                )
                raise Exception(f"No assets for file: {file_id}")

            project_assets_by_id = {asset_record.asset_id: asset_record}
        else:
            project_files = await asset_model.get_all_project_assets(
                asset_project_id=project.project_id,
                asset_type=AssetTypeEnum.FILE.value,
            )
            project_assets_by_id = {
                record.asset_id: record for record in project_files
            }

        if len(project_assets_by_id) == 0:
            task_instance.update_state(
                state="FAILURE",
                meta={"signal": ResponseSignal.NO_FILES_ERROR.value},
            )
            await idempotency_manager.update_task_status(
                execution_id=task_record.execution_id,
                status="FAILURE",
                result={"signal": ResponseSignal.NO_FILES_ERROR.value},
            )
            raise Exception(f"No files found for project_id: {project.project_id}")

        process_controller = ProcessController(project_id=project_id)
        chunk_model = await ChunkModel.create_instance(db_client=db_client)

        no_records = 0
        no_files = 0
        skipped_files = []
        all_chunk_records = []
        is_reset = int(do_reset or 0) == 1
        batch_uuid = uuid.UUID(str(index_batch_id)) if (is_reset and index_batch_id) else None
        if is_reset and batch_uuid is None:
            # Defensive: reset flows should provide a batch id; generate one to
            # avoid staging rows with NULL batch id (which would look "current").
            batch_uuid = uuid.uuid4()

        for asset_id, asset_record in project_assets_by_id.items():
            asset_name = asset_record.asset_name
            try:
                file_content = process_controller.get_file_content(file_id=asset_name)
                if file_content is None:
                    raise ValueError("file content could not be read")

                file_chunks = process_controller.process_file_content(
                    file_content=file_content,
                    file_id=asset_name,
                    chunk_size=chunk_size,
                    overlap_size=overlap_size,
                    asset_metadata=getattr(asset_record, "asset_config", None),
                )

                if not file_chunks:
                    raise ValueError("no chunks produced from file")

                for i, chunk in enumerate(file_chunks):
                    all_chunk_records.append(
                        DataChunk(
                            chunk_text=chunk.page_content,
                            chunk_metadata=chunk.metadata,
                            chunk_order=i + 1,
                            chunk_project_id=project.project_id,
                            chunk_asset_id=asset_id,
                            chunk_hash=compute_chunk_hash(chunk.page_content),
                            chunk_batch_id=batch_uuid if is_reset else None,
                        )
                    )
                no_files += 1
            except Exception as e:
                logger.error(
                    "Error while processing file_id=%s: %s", asset_name, e, exc_info=True
                )
                skipped_files.append(
                    {"asset_id": asset_id, "file_id": asset_name, "reason": str(e)}
                )

        # Reset is all-or-nothing: if any file failed, do NOT insert staged rows
        # and do NOT touch the current active index/chunks.
        if is_reset and skipped_files:
            raise RuntimeError(
                "Project reset stopped because one or more files could not be processed: "
                + "; ".join(item["file_id"] for item in skipped_files)
            )

        # Non-reset: old behavior (insert/skip duplicates by per-asset hash).
        # Reset: stage rows under a batch id. Do NOT delete the active collection
        # or current chunks here; activation happens after successful indexing.
        if is_reset:
            if not all_chunk_records:
                # Nothing to stage (e.g. no files produced chunks) - treat as failure
                # to avoid activating an empty replacement.
                raise RuntimeError("Project reset produced no chunks to index.")
            insert_stats = await chunk_model.insert_staged_chunks(chunks=all_chunk_records)
        else:
            insert_stats = await chunk_model.insert_new_chunks(chunks=all_chunk_records)

        no_records = insert_stats["inserted"]

        result = {
            "signal": ResponseSignal.PROCESSING_SUCCESS.value,
            "inserted_chunks": no_records,
            "processed_files": no_files,
            "skipped_files": skipped_files,
            "project_id": project_id,
            "do_reset": do_reset,
            "skipped_duplicate_chunks": insert_stats["skipped_duplicates"],
            "index_batch_id": str(batch_uuid) if is_reset else None,
        }

        task_instance.update_state(
            state="SUCCESS",
            meta={"signal": ResponseSignal.PROCESSING_SUCCESS.value},
        )
        await idempotency_manager.update_task_status(
            execution_id=task_record.execution_id,
            status="SUCCESS",
            result=result,
        )

        logger.info("inserted_chunks: %s", no_records)
        return result

    except Exception:
        logger.exception("Task failed")
        if idempotency_manager and task_record:
            await idempotency_manager.update_task_status(
                execution_id=task_record.execution_id,
                status="FAILURE",
                result={"signal": ResponseSignal.PROCESSING_FAILED.value},
            )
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
