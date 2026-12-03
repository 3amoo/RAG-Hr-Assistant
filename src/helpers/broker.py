from amqp.exceptions import AMQPError
from fastapi import status
from fastapi.responses import JSONResponse
from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import (
    ConnectionError as RedisConnectionError,
    TimeoutError as RedisTimeoutError,
)

import logging

logger = logging.getLogger("uvicorn.error")

# Celery can surface broker failures as kombu errors, raw AMQP errors, or
# Redis errors depending on CELERY_BROKER_URL. All mean "cannot enqueue".
BROKER_UNAVAILABLE_ERRORS = (
    KombuOperationalError,
    AMQPError,
    RedisConnectionError,
    RedisTimeoutError,
)


def broker_unavailable_response(error):
    logger.error("Celery broker unavailable: %s", error)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Task queue unavailable; check RabbitMQ/Redis and retry."},
    )