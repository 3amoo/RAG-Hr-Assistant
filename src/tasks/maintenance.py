# ======================================================
# Import Libs
# ======================================================

import asyncio
import logging

from celery_app import celery_app, get_setup_utils
from utils.idempotency_manager import IdempotencyManager


# ======================================================
# Func.
# ======================================================
# - clean_celery_executions_table — Celery beat task to prune old claims
# - _clean_celery_executions_table — claim and run claim cleanup idempotently
# - ensure_keyword_indexes — Celery task to upgrade dynamic vector tables
# - _ensure_keyword_indexes — add keyword column/index idempotently
# ======================================================

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="tasks.maintenance.clean_celery_executions_table",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 3, "countdown": 60},
)
def clean_celery_executions_table(self):
    return asyncio.run(_clean_celery_executions_table(self))


async def _clean_celery_executions_table(task_instance):
    db_engine, vectordb_client = None, None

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
        deleted = await idempotency_manager.cleanup_old_tasks(time_retention=86400)
        logger.info("Deleted %s old task records", deleted)

        return {"deleted": deleted}

    except Exception:
        logger.exception("Task failed")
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


@celery_app.task(
    bind=True,
    name="tasks.maintenance.ensure_keyword_indexes",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 3, "countdown": 60},
)
def ensure_keyword_indexes(self):
    return asyncio.run(_ensure_keyword_indexes(self))


async def _ensure_keyword_indexes(task_instance):
    db_engine, vectordb_client = None, None

    try:
        (
            db_engine,
            db_client,
            generation_client,
            embedding_client,
            vectordb_client,
            template_parser,
        ) = await get_setup_utils()

        collections = await vectordb_client.list_all_collections()
        upgraded = []
        for collection_name in collections:
            if await vectordb_client.ensure_keyword_index(
                collection_name=collection_name
            ):
                upgraded.append(collection_name)

        logger.info("Ensured keyword index on %s collections", len(upgraded))
        return {"collections": upgraded}

    except Exception:
        logger.exception("Task failed")
        raise
    finally:
        try:
            if db_engine:
                await db_engine.dispose()
        except Exception:
            logger.exception("Failed to dispose database engine during keyword index maintenance")

        try:
            if vectordb_client:
                await vectordb_client.disconnect()
        except Exception:
            logger.exception("Failed to disconnect vector DB client during keyword index maintenance")