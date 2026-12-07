"""Local feature readiness and cached startup checks."""

import asyncio
import logging
from datetime import datetime, timezone
from functools import lru_cache
from importlib import import_module
from shutil import which

from sqlalchemy.ext.asyncio import AsyncSession

from app import models, paths
from app.config import get_config
from app.db_models import TranslationConfigDB
from app.services import connections, context_mode, model_catalog, notebooklm_service, rag_index
from app.services.history_service import REPORT_FILENAME
from app.services.vector_store_service import vector_store_is_enabled

logger = logging.getLogger(__name__)

_notebooklm_status = models.NotebookLMCapability()
_notebooklm_lock = asyncio.Lock()


@lru_cache(maxsize=1)
def scan_corpus() -> models.CorpusCapability:
    """Check that the bundled reports can be read as nonempty UTF-8 markdown."""
    periods = []
    try:
        for report in paths.GROUND_TRUTH_DIR.iterdir():
            match = REPORT_FILENAME.fullmatch(report.name)
            if not match or not report.is_file():
                continue
            start, end = map(int, match.groups())
            if start > end:
                continue
            try:
                if report.read_text(encoding="utf-8").strip():
                    periods.append((start, end))
            except (OSError, UnicodeError):
                logger.warning("Cannot read historical report %s", report.name)
    except OSError:
        return models.CorpusCapability(
            ok=False, reports=0, reason="The historical reports directory is missing or unreadable.",
        )

    if not periods:
        return models.CorpusCapability(
            ok=False, reports=0, reason="No readable historical reports were found.",
        )
    return models.CorpusCapability(
        ok=True, reports=len(periods),
        first_year=min(start for start, _ in periods),
        last_year=max(end for _, end in periods),
    )


@lru_cache(maxsize=1)
def spacy_status() -> models.SpacyCapability:
    try:
        import_module("en_core_web_sm")
    except (ImportError, OSError):
        return models.SpacyCapability(
            installed=False, reason="Scan Timeline uses a simpler name finder.",
        )
    return models.SpacyCapability(installed=True)


async def recheck_notebooklm() -> models.NotebookLMCapability:
    global _notebooklm_status

    async with _notebooklm_lock:
        if get_config().in_container:
            _notebooklm_status = models.NotebookLMCapability(
                checked_at=datetime.now(timezone.utc),
                reason="Not available in Docker: NotebookLM needs a browser login on the host.",
            )
            return _notebooklm_status
        result = await notebooklm_service.check_available()
        _notebooklm_status = models.NotebookLMCapability(
            installed=result["available"] or which("nlm") is not None,
            authenticated=result["authenticated"],
            checked_at=datetime.now(timezone.utc),
        )
        return _notebooklm_status


def _connection_availability(name: str, status: models.ProviderConnectionStatus) -> models.Availability:
    reasons = {
        "none": f"{name} connection is not set up.",
        "saved": f"{name} connection is saved but not tested.",
        "failed": f"{name} connection test failed.",
    }
    return models.Availability(available=status.state == "connected", reason=reasons.get(status.state))


def _context_status(
    configured: str, source: str, rag: models.RagCapability, embeddings: models.Availability
) -> models.ContextCapability:
    """What a request that names no mode would do now. Explicit Smart Search that cannot run is "unavailable"."""
    reason = context_mode.unavailable_reason(rag, embeddings)
    if configured == "full":
        effective, reason = "full", None
    elif reason is None:
        effective = "rag"
    else:
        effective = "full" if configured == "auto" else "unavailable"
    return models.ContextCapability(configured=configured, source=source, effective=effective, reason=reason)


async def _rag_status(db: AsyncSession) -> models.RagCapability:
    auto_update = await rag_index.auto_update_enabled(db)
    if not vector_store_is_enabled():
        return models.RagCapability(state="disabled", chunks=0, auto_update=auto_update)
    freshness = await asyncio.to_thread(rag_index.check_freshness)
    return rag_index.to_capability(freshness, auto_update)


async def smart_search_unavailable(db: AsyncSession) -> str | None:
    """Why Smart Search cannot run now (index or embeddings), or None when it can."""
    status = await connections.get_connection_status(db)
    embeddings = _connection_availability("Google", status.providers["google"])
    return context_mode.unavailable_reason(await _rag_status(db), embeddings)


async def get_capabilities(db: AsyncSession) -> models.CapabilitiesResponse:
    status = await connections.get_connection_status(db)
    catalog = await model_catalog.list_enabled_models(db)
    generation = models.GenerationCapability(
        **status.model_dump(),
        retired_models={
            provider: [model for model in items if model.retired_at is not None]
            for provider, items in catalog.items()
        },
    )
    embeddings = _connection_availability("Google", status.providers["google"])
    rag = await _rag_status(db)

    deepl_status = status.providers["deepl"]
    deepl_connection = _connection_availability("DeepL", deepl_status)
    config = await db.get(TranslationConfigDB, 1)
    deepl_enabled = bool(config and config.enabled)
    return models.CapabilitiesResponse(
        generation=generation,
        embeddings=embeddings,
        tts=embeddings,
        rag=rag,
        context=_context_status(*await context_mode.get_configured(db), rag, embeddings),
        corpus=scan_corpus(),
        date_range=models.DateRangeCapability(min=models.MIN_DEVIATION_DATE, max=models.MAX_DEVIATION_DATE),
        translation=models.TranslationCapability(
            deepl=models.DeepLCapability(
                **deepl_status.model_dump(),
                enabled=deepl_enabled,
                available=deepl_connection.available and deepl_enabled,
                reason=deepl_connection.reason or (None if deepl_enabled else "DeepL translation is disabled."),
            ),
            ai=models.Availability(
                available=status.ready,
                reason=None if status.ready else "Connect a provider and select a language model.",
            ),
        ),
        images=models.ImagesCapability(key="env" if get_config().pollinations_api_key else "none"),
        notebooklm=_notebooklm_status,
        spacy=spacy_status(),
    )
