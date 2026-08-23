"""RQ worker entry point (Phase 4).

Run as `python -m app.queue.worker` (the compose `worker` service does exactly this). It
consumes the queue the inbound webhook enqueues to and runs the LangGraph pipeline in this
separate process — which is why the checkpointer is Postgres-backed (shared with the API),
not an in-process MemorySaver.
"""

from __future__ import annotations

from rq import Worker

from app.config import get_settings
from app.logging import configure_logging, get_logger
from app.queue.connection import get_queue, get_redis

log = get_logger(__name__)


def main() -> None:
    configure_logging()
    settings = get_settings()
    log.info("worker.starting", queue=settings.queue_name)
    worker = Worker([get_queue()], connection=get_redis())
    worker.work(with_scheduler=False)


if __name__ == "__main__":
    main()
