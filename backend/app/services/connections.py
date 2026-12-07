"""Resolve provider connections and keep a synchronous snapshot of saved rows."""

import asyncio
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import quote, quote_plus

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import ConnectionCheckDB, EnabledModelDB, LLMConfigDB, ProviderConnectionDB
from app.models import (
    ConnectionResponse, ConnectionSource, ConnectionStatusResponse, ConnectionTestResponse, ConnectionUpdate,
    ConnectionUpdateResponse, GlobalConnectionModel, ProviderConnectionStatus,
)

from app.services.provider_catalog import fetch_models

# Fields supported by each provider, mapped to their environment fallbacks.
PROVIDER_ENV = {
    "google": {"api_key": "GEMINI_API_KEY"},
    "openrouter": {"api_key": "OPENROUTER_API_KEY"},
    "anthropic": {"api_key": "ANTHROPIC_API_KEY"},
    "openai": {"api_key": "OPENAI_API_KEY"},
    "cliproxy": {"api_key": "CLIPROXY_API_KEY", "base_url": "CLIPROXY_BASE_URL"},
    "deepl": {"api_key": "DEEPL_API_KEY"},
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
_connection_revisions = dict.fromkeys(PROVIDER_ENV, 0)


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


async def get_connection_status(db: AsyncSession) -> ConnectionStatusResponse:
    async with _write_lock:
        checks = {row.provider: row for row in await db.scalars(select(ConnectionCheckDB))}
        providers = {}
        for provider in PROVIDER_ENV:
            source = resolve_connection(provider).source
            check = checks.get(provider) if source != "none" else None
            if check is None:
                providers[provider] = ProviderConnectionStatus(
                    source=source, state="none" if source == "none" else "saved",
                )
            else:
                providers[provider] = ProviderConnectionStatus(
                    source=source,
                    state="connected" if check.ok else "failed",
                    checked_at=check.checked_at.replace(tzinfo=timezone.utc),
                    error=check.error,
                )

        config = await db.get(LLMConfigDB, 1)
        provider = config.provider if config else None
        model = config.model_name if config else None
        ready = bool(
            provider in providers and model and providers[provider].state == "connected"
            and await db.get(EnabledModelDB, (provider, model)) is not None
        )
        return ConnectionStatusResponse(
            providers=providers, ready=ready,
            global_model=GlobalConnectionModel(provider=provider, model=model),
        )


def deepl_tier(api_key: str) -> str:
    return "free" if api_key.endswith(":fx") else "pro"


async def _probe_connection(
    provider: str, connection: Connection, client: httpx.AsyncClient
) -> int | None:
    if provider == "openrouter":
        response = await client.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {connection.api_key}"},
        )
        response.raise_for_status()
    elif provider == "deepl":
        host = "api-free.deepl.com" if deepl_tier(connection.api_key) == "free" else "api.deepl.com"
        response = await client.get(
            f"https://{host}/v2/usage",
            headers={"Authorization": f"DeepL-Auth-Key {connection.api_key}"},
        )
        response.raise_for_status()
        usage = response.json()
        return int(usage["character_limit"]) - int(usage["character_count"])
    else:
        await fetch_models(client, provider, connection)
    return None


def _provider_http_error(response: httpx.Response, api_key: str | None) -> str:
    summary = f"Provider returned HTTP {response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return summary
    if not isinstance(payload, dict):
        return summary

    error = payload.get("error")
    message = error.get("message") if isinstance(error, dict) else payload.get("message")
    if not isinstance(message, str):
        return summary
    if api_key:
        for secret in {api_key, quote(api_key, safe=""), quote_plus(api_key)}:
            message = message.replace(secret, "[redacted]")

    message = " ".join(message.split())[:300]
    return f"{summary} ({message})" if message else summary


async def test_connection(
    db: AsyncSession, provider: str, client: httpx.AsyncClient
) -> ConnectionTestResponse:
    async with _write_lock:
        connection = resolve_connection(provider)
        revision = _connection_revisions[provider]

    error = None
    quota = None
    if connection.source == "none":
        error = "Save a connection before testing it."
    else:
        try:
            quota = await _probe_connection(provider, connection, client)
        except httpx.HTTPStatusError as exc:
            error = _provider_http_error(exc.response, connection.api_key)
        except httpx.TimeoutException:
            error = "Provider request timed out"
        except (httpx.RequestError, httpx.InvalidURL):
            error = "Could not reach the provider"
        except (ValueError, KeyError, TypeError, AttributeError):
            error = "Invalid provider response"

    async with _write_lock:
        checked_at = datetime.now(timezone.utc)
        if revision != _connection_revisions[provider] or connection != resolve_connection(provider):
            return ConnectionTestResponse(
                ok=False, checked_at=checked_at, error="Connection changed during the test",
            )
        await db.merge(ConnectionCheckDB(
            provider=provider, checked_at=checked_at, ok=error is None, error=error,
        ))
        await db.commit()
        return ConnectionTestResponse(ok=error is None, checked_at=checked_at, error=error, quota=quota)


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

        await db.execute(delete(ConnectionCheckDB).where(ConnectionCheckDB.provider == provider))
        await db.commit()
        _connection_revisions[provider] += 1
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
        for table in (ProviderConnectionDB, ConnectionCheckDB):
            statement = delete(table)
            if provider is not None:
                statement = statement.where(table.provider == provider)
            await db.execute(statement)
        await db.commit()
        for cleared_provider in (PROVIDER_ENV if provider is None else (provider,)):
            _connection_revisions[cleared_provider] += 1

        if provider is None:
            _saved.clear()
        else:
            _saved.pop(provider, None)
        return environment_fallbacks()
