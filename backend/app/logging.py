"""Structured logging setup via structlog.

Console-friendly rendering locally; JSON when LOG_JSON=true (for log aggregation
in a deployed environment). Import and call configure_logging() once at startup.
"""

from __future__ import annotations

import logging
import sys

import structlog

from app.config import get_settings

# Noisy third-party loggers. google_genai logs an "AFC is enabled …" notice on every
# structured-output call (LangChain sends a tool schema, which trips the SDK's automatic-
# function-calling path — harmless here, since LangChain parses the tool call itself);
# httpx logs every HTTP request. Real API failures still raise exceptions, so silencing
# these loggers is safe.
_NOISY_LOGGERS = ("google_genai", "google_genai.models", "httpx")


def _quiet_noisy_loggers() -> None:
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.ERROR)


# Applied at import time (app.logging is imported very early, before any LLM/HTTP call) so
# the suppression does not depend on when configure_logging() runs under uvicorn/RQ.
_quiet_noisy_loggers()


def configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)
    _quiet_noisy_loggers()  # re-assert after basicConfig, in case anything reset levels

    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    renderer = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
