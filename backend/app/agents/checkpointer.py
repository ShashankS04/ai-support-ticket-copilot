"""LangGraph checkpointer factory (Phase 4).

The graph is keyed by `thread_id = ticket_id`, so its checkpointer holds per-ticket
conversation state. Once the pipeline runs in a separate worker process (not just the API),
an in-process MemorySaver can't be shared and leaks/loses state across restarts — so the
default is a Postgres-backed saver on a shared connection pool. `CHECKPOINTER=memory`
keeps the single-process MemorySaver as a fallback (e.g. running without a worker).
"""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.logging import get_logger

log = get_logger(__name__)


def _psycopg_dsn(database_url: str) -> str:
    """SQLAlchemy URL ('postgresql+psycopg://…') -> libpq DSN ('postgresql://…')."""
    return database_url.replace("+psycopg", "", 1)


@lru_cache
def get_checkpointer():
    """Return a process-wide checkpointer; Postgres by default, MemorySaver if configured."""
    settings = get_settings()
    if settings.checkpointer.lower() == "memory":
        from langgraph.checkpoint.memory import MemorySaver

        log.info("checkpointer.ready", backend="memory")
        return MemorySaver()

    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=_psycopg_dsn(settings.database_url),
        max_size=10,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    pool.open()
    saver = PostgresSaver(pool)
    saver.setup()  # idempotent: creates the checkpoint tables if absent
    log.info("checkpointer.ready", backend="postgres")
    return saver
