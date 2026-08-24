"""Shared Redis connection + RQ queue factory (Phase 4).

The inbound webhook enqueues a job here and returns immediately; the worker process
(app/queue/worker.py) consumes the same queue and runs the pipeline. Keeping the Redis
client and queue construction in one place means the webhook, the worker, and the rate
limiter all talk to Redis the same way.
"""

from __future__ import annotations

from functools import lru_cache

from redis import Redis
from rq import Queue

from app.config import get_settings


@lru_cache
def get_redis() -> Redis:
    """Process-wide Redis client (also used by the rate limiter)."""
    return Redis.from_url(get_settings().redis_url)


@lru_cache
def get_queue() -> Queue:
    """The RQ queue the webhook enqueues to and the worker consumes."""
    settings = get_settings()
    return Queue(settings.queue_name, connection=get_redis())
