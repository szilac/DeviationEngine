"""
Terminal log: one switch (LOG_LEVEL), a short format, quiet libraries.

INFO contract: one line per milestone a user cares about (app ready, generation started,
context built, each agent step with model and duration, saved or failed, indexing done).
WARNING: degradations (context fallback, retries, skipped extraction). ERROR: failures.
Everything else is DEBUG, which keeps all the detail.

Every line carries a short tag ([a3f9]) set per request by the middleware, so lines from
concurrent generations in several tabs can be told apart.
"""

import logging
import uuid
from contextvars import ContextVar
from typing import Optional

from app.config import get_config

log_tag: ContextVar[str] = ContextVar("log_tag", default="-")

# Chatty at INFO; shown at their old level only when LOG_LEVEL=DEBUG.
THIRD_PARTY = ("httpx", "httpcore", "urllib3", "chromadb", "google", "google_genai", "openai", "anthropic",
               "aiosqlite", "asyncio", "multipart", "pydantic_ai")


def new_tag() -> str:
    """Set and return a fresh 4-character tag for the current context (a request or a job)."""
    tag = uuid.uuid4().hex[:4]
    log_tag.set(tag)
    return tag


class _Context(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.tag = log_tag.get()
        record.short = record.name.rsplit(".", 1)[-1]
        return True


def configure_logging(level: Optional[str] = None) -> str:
    """Configure the root logger; returns the level used. Safe to call more than once."""
    level = (level or get_config().log_level).upper()
    debug = level == "DEBUG"
    fmt = "%(asctime)s %(levelname)-7s %(short)-22s [%(tag)s] %(message)s"
    if debug:
        fmt += "  (%(filename)s:%(lineno)d)"
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(fmt, datefmt="%H:%M:%S"))
    handler.addFilter(_Context())

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in THIRD_PARTY:
        logging.getLogger(name).setLevel(logging.INFO if debug else logging.WARNING)
    # uvicorn prints its own access line per request; the middleware logs errors instead.
    logging.getLogger("uvicorn.access").setLevel(logging.INFO if debug else logging.WARNING)
    # SQL statements (formerly DEBUG=true / echo).
    logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO if debug else logging.WARNING)
    return level
