"""Resolve provider connections and keep a synchronous snapshot of saved rows."""

import asyncio
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import ProviderConnectionDB
from app.models import ConnectionResponse, ConnectionSource, ConnectionUpdate, ConnectionUpdateResponse

# Fields supported by each provider, mapped to their environment fallbacks.
PROVIDER_ENV = {
    "google": {"api_key": "GEMINI_API_KEY"},
    "openrouter": {"api_key": "OPENROUTER_API_KEY"},
    "anthropic": {"api_key": "ANTHROPIC_API_KEY"},
    "openai": {"api_key": "OPENAI_API_KEY"},
    "cliproxy": {"api_key": "CLIPROXY_API_KEY", "base_url": "CLIPROXY_BASE_URL"},
    "deepl": {"api_key": "DEEPL_API_KEY"},
    "ollama": {"base_url": "OLLAMA_BASE_URL"},
}


@dataclass(frozen=True)
class Connection:
    api_key: str | None = field(repr=False)
    base_url: str | None
    source: ConnectionSource


@dataclass(frozen=True)
class _SavedConnection:
    api_key: str | None = field(repr=False)
    base_url: str | None
    updated_at: datetime


_saved: dict[str, _SavedConnection] = {}
_write_lock = asyncio.Lock()


def _nonempty(value: str | None) -> str | None:
    return value.strip() or None if value else None


def _environment_fields(provider: str, saved: _SavedConnection | None) -> dict[str, str]:
    values = {}
    for name, env_var in PROVIDER_ENV.get(provider, {}).items():
        if not saved or not getattr(saved, name):
            value = _nonempty(os.getenv(env_var))
            if value is not None:
                values[name] = value
    return values


def resolve_connection(provider: str) -> Connection:
    """Resolve saved values first and read environment fallbacks on each call."""
    saved = _saved.get(provider)
    env = _environment_fields(provider, saved)
    api_key = (saved.api_key if saved else None) or env.get("api_key")
    base_url = (saved.base_url if saved else None) or env.get("base_url")
    source: ConnectionSource = "saved" if saved else "env" if env else "none"
    if provider == "cliproxy" and base_url is None:
        base_url = "http://localhost:8317/v1"
    return Connection(api_key=api_key, base_url=base_url, source=source)


def connection_response(provider: str) -> ConnectionResponse:
    saved = _saved.get(provider)
    connection = resolve_connection(provider)
    return ConnectionResponse(
        source=connection.source,
        base_url=connection.base_url,
        updated_at=saved.updated_at if saved else None,
    )


def environment_fallbacks() -> list[str]:
    return [provider for provider in PROVIDER_ENV if _environment_fields(provider, _saved.get(provider))]


def _snapshot(row: ProviderConnectionDB) -> _SavedConnection | None:
    api_key = _nonempty(row.api_key)
    base_url = _nonempty(row.base_url)
    if api_key or base_url:
        return _SavedConnection(api_key, base_url, row.updated_at)
    return None


async def load_connections(db: AsyncSession) -> None:
    """Replace the in-process snapshot with the database contents at startup."""
    global _saved

    async with _write_lock:
        rows = (await db.execute(select(ProviderConnectionDB))).scalars()
        _saved = {row.provider: saved for row in rows if (saved := _snapshot(row)) is not None}


async def save_connection(
    db: AsyncSession, provider: str, request: ConnectionUpdate
) -> ConnectionUpdateResponse:
    """Update supplied fields and publish the snapshot after the database commit."""
    changes = {name: _nonempty(value) for name, value in request.model_dump(exclude_unset=True).items()}
    if any(value and name not in PROVIDER_ENV[provider] for name, value in changes.items()):
        raise ValueError(f"Unsupported connection field for {provider}")

    if not changes:
        return ConnectionUpdateResponse(**connection_response(provider).model_dump())

    async with _write_lock:
        existing = await db.get(ProviderConnectionDB, provider, populate_existing=True)
        row = existing if existing is not None else ProviderConnectionDB(provider=provider)
        for name, value in changes.items():
            setattr(row, name, value)
        row.updated_at = datetime.now(timezone.utc)
        saved = _snapshot(row)
        if saved is not None:
            db.add(row)
        elif existing is not None:
            await db.delete(row)

        await db.commit()
        if saved is None:
            _saved.pop(provider, None)
        else:
            _saved[provider] = saved
        response = ConnectionUpdateResponse(**connection_response(provider).model_dump())
        if None in changes.values():
            response.environment_fallbacks = environment_fallbacks()
        return response


async def clear_connections(db: AsyncSession, provider: str | None = None) -> list[str]:
    async with _write_lock:
        statement = delete(ProviderConnectionDB)
        if provider is not None:
            statement = statement.where(ProviderConnectionDB.provider == provider)
        await db.execute(statement)
        await db.commit()

        if provider is None:
            _saved.clear()
        else:
            _saved.pop(provider, None)
        return environment_fallbacks()
