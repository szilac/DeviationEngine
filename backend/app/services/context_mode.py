"""Context mode: which historical context a generation uses.

``auto`` uses Smart Search (``rag``) when the index and embeddings are available and Full
Context (``full``) otherwise. ``rag`` and ``full`` are explicit: they never change silently.
The configured mode is saved in ``app_settings``; the environment variable is the fallback
and ``full`` the default. ``legacy`` is an alias for ``full``.
"""

import logging
import os
from dataclasses import dataclass, replace
from typing import Awaitable, Callable, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app import models
from app.exceptions import ContextRetrievalError
from app.services import app_settings

logger = logging.getLogger(__name__)

SETTING_KEY = "context_mode"
DEFAULT_MODE = "full"
MODES = ("auto", "rag", "full")

T = TypeVar("T")


@dataclass(frozen=True)
class ContextDecision:
    """What a generation asked for, what it used, and why they differ (auto only)."""

    requested: str
    used: str
    fallback_reason: str | None = None


def normalize(value: object) -> str | None:
    """A known mode name (``legacy`` read as ``full``), or None."""
    if not isinstance(value, str):
        return None
    mode = value.strip().lower()
    mode = "full" if mode == "legacy" else mode
    return mode if mode in MODES else None


async def get_configured(db: AsyncSession) -> tuple[str, str]:
    """The default mode and where it comes from: saved, then env, then default."""
    saved = normalize(await app_settings.get_setting(db, SETTING_KEY))
    if saved:
        return saved, "saved"
    from_env = normalize(os.getenv("CONTEXT_RETRIEVAL_MODE"))
    if from_env:
        return from_env, "env"
    return DEFAULT_MODE, "default"


async def set_configured(db: AsyncSession, value: str) -> str:
    mode = normalize(value)
    if mode is None:
        raise ValueError("Context mode must be auto, rag or full.")
    await app_settings.set_setting(db, SETTING_KEY, mode)
    return mode


def unavailable_reason(rag: models.RagCapability, embeddings: models.Availability) -> str | None:
    """Why Smart Search cannot run now, or None when it can."""
    if rag.usable and embeddings.available:
        return None
    if rag.state == "disabled":
        return "The vector store is disabled."
    if not embeddings.available:
        return embeddings.reason
    if rag.state == "missing":
        return "The ground truth index is missing."
    if rag.state == "incompatible":
        return "The ground truth index was built with different embedding settings and needs a rebuild."
    if rag.state == "rebuilding":
        return "The ground truth index is being rebuilt."
    return "The ground truth index is unavailable."


async def decide(db: AsyncSession, requested: str | None = None) -> ContextDecision:
    """Resolve a request (None = the configured mode) before any retrieval or model call."""
    mode = normalize(requested) or (await get_configured(db))[0]
    if mode == "full":
        return ContextDecision("full", "full")

    from app.services import capabilities  # imports history_service, so not at module level

    reason = await capabilities.smart_search_unavailable(db)
    if reason is None:
        return ContextDecision(mode, "rag")
    if mode == "rag":
        raise ContextRetrievalError(reason)
    logger.warning("Auto context mode is using Full Context: %s", reason)
    return ContextDecision("auto", "full", reason)


async def retrieve(
    decision: ContextDecision, fetch: Callable[[str], Awaitable[T]]
) -> tuple[T, ContextDecision]:
    """Run ``fetch(mode)`` for the decided mode. Only auto falls back, to Full Context, and says so."""
    try:
        return await fetch(decision.used), decision
    except ContextRetrievalError as error:
        if decision.requested != "auto" or decision.used != "rag":
            raise
        logger.warning("Auto context mode fell back to Full Context: %s", error.cause)
        return await fetch("full"), replace(decision, used="full", fallback_reason=error.cause)
