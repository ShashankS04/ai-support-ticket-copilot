"""FastAPI application entrypoint.

Exposes health/readiness, the synchronous /tickets endpoint, and the async /inbound/email
webhook. The LangGraph checkpointer is warmed at startup so its Postgres tables are created
(and any misconfiguration surfaces) before the first ticket, not on the first request.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from app.agents.checkpointer import get_checkpointer
from app.api.inbound import router as inbound_router
from app.api.review import router as review_router
from app.api.tickets import router as tickets_router
from app.config import get_settings
from app.db.base import SessionLocal, engine
from app.logging import configure_logging, get_logger
from app.taxonomy.loader import load_active_taxonomy

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()
    log.info("app.startup", env=settings.app_env, llm_provider=settings.llm_provider)
    # Initialize the checkpointer (creates its tables if using Postgres) before serving.
    get_checkpointer()
    yield
    log.info("app.shutdown")


app = FastAPI(title="AI Support Ticket Copilot", version="0.1.0", lifespan=lifespan)
app.include_router(tickets_router)
app.include_router(review_router)
app.include_router(inbound_router)


@app.get("/health")
def health() -> dict:
    """Liveness: the process is up."""
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict:
    """Readiness: dependencies reachable and taxonomy seeded."""
    checks: dict[str, str] = {}

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - report, don't crash the probe
        checks["database"] = f"error: {exc}"

    try:
        with SessionLocal() as session:
            taxonomy = load_active_taxonomy(session)
        checks["taxonomy"] = (
            f"v{taxonomy.version} ({len(taxonomy.categories)} categories)"
            if taxonomy
            else "not loaded"
        )
    except Exception as exc:  # noqa: BLE001
        checks["taxonomy"] = f"error: {exc}"

    ready = all(v == "ok" or v.startswith("v") for v in checks.values())
    return {"status": "ready" if ready else "degraded", "checks": checks}
