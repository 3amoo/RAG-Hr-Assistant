# ======================================================
# Import Libs
# ======================================================

import asyncio
import logging

from celery import chain

from celery_app import celery_app
from tasks.data_indexing import _index_data_content
from tasks.file_processing import process_project_files


# ======================================================
# Func.
# ======================================================
# - push_after_process_task — queue indexing after processing completes
# - process_and_push_workflow — chain process, index and answer steps
# ======================================================

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="tasks.process_workflow.push_after_process_task",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 3, "countdown": 60},
)
def push_after_process_task(self, prev_task_result, run_id: str = None, generation_id: str = None):
    # A duplicate/claimed processing task may finish with no result. That is a
    # normal skip, not malformed output: retrying it cannot change the outcome.
    if prev_task_result is None:
        logger.warning(
            "Skipping indexing because the process task returned no result (run_id=%s)",
            run_id,
        )
        return {
            "skipped": True,
            "reason": "process task returned no result",
            "run_id": run_id,
        }

    if not isinstance(prev_task_result, dict):
        raise ValueError(
            "push_after_process_task expects the result of "
            "process_project_files, got %r" % (prev_task_result,)
        )

    project_id = prev_task_result.get("project_id")
    do_reset = prev_task_result.get("do_reset")

    if project_id is None:
        raise ValueError("process_project_files result is missing project_id")

    task_results = asyncio.run(
        _index_data_content(
            self, project_id, do_reset,
            run_id=run_id,
            generation_id=generation_id,
        )
    )

    return {
        "project_id": project_id,
        "do_reset": do_reset,
        "run_id": run_id,
        "generation_id": generation_id,
        "task_results": task_results,
    }


@celery_app.task(
    bind=True,
    name="tasks.process_workflow.process_and_push_workflow",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 3, "countdown": 60},
)
def process_and_push_workflow(self, project_id: int, file_id: str,
                              chunk_size: int, overlap_size: int, do_reset: int,
                              run_id: str = None, generation_id: str = None):
    workflow = chain(
        process_project_files.s(
            project_id, file_id, chunk_size, overlap_size, do_reset
        ),
        push_after_process_task.s(run_id=run_id, generation_id=generation_id),
    )

    result = workflow.apply_async()

    return {
        "signal": "WORKFLOW_STARTED",
        "workflow_id": result.id,
        "run_id": run_id,
        "generation_id": generation_id,
        "tasks": [
            "tasks.file_processing.process_project_files",
            "tasks.data_indexing.index_data_content",
        ],
    }