"""Diagnostics toggles: RAG debug logging and agent prompt logging.

Saved in ``app_settings`` and kept in an in-process snapshot (loaded at startup, updated on every
write through the API) so readers stay synchronous and see a change without a restart. The
environment variables are the fallback while nothing is saved.
"""

import os

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import app_settings

RAG_DEBUG_MODE = "rag_debug_mode"
DEBUG_AGENT_PROMPTS = "debug_agent_prompts"

_KEYS = (RAG_DEBUG_MODE, DEBUG_AGENT_PROMPTS)

_saved: dict[str, bool] = {}


def rag_debug_mode() -> bool:
    return _saved.get(RAG_DEBUG_MODE, os.getenv("RAG_DEBUG_MODE", "false").lower() == "true")


def debug_agent_prompts() -> bool:
    return _saved.get(DEBUG_AGENT_PROMPTS, os.getenv("DEBUG_AGENT_PROMPTS", "false").lower() == "true")


async def load_diagnostics(db: AsyncSession) -> None:
    """Replace the in-process snapshot with the saved values at startup."""
    saved = {}
    for key in _KEYS:
        value = await app_settings.get_setting(db, key)
        if value is not None:
            saved[key] = value == "true"
    _saved.clear()
    _saved.update(saved)


async def set_diagnostic(db: AsyncSession, key: str, enabled: bool) -> None:
    await app_settings.set_setting(db, key, "true" if enabled else "false")
    _saved[key] = enabled
