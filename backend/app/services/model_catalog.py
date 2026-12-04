"""Fetch provider catalogues on demand and persist only enabled models."""

import asyncio
from collections import defaultdict
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import AgentLLMConfigDB, EnabledModelDB, LLMConfigDB
from app.exceptions import ConfigurationError
from app.models import EnabledModelResponse, EnabledModelsRequest, LLMProvider, ModelRefreshResponse
from app.services.connections import Connection, resolve_connection
from app.services.provider_catalog import fetch_models

DEFAULT_MODEL_PREFERENCES = {
    "google": ("gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-flash-latest"),
    "anthropic": ("claude-sonnet-5-5", "claude-sonnet-5", "claude-haiku-5-5"),
    "openai": ("gpt-6-sol", "gpt-6.2-sol", "gpt-6-luna"),
    "openrouter": ("deepseek/deepseek-v3.2", "z-ai/glm-5", "moonshotai/kimi-k2.5"),
    "cliproxy": ("gemini-4-neon-xhigh", "claude-sonnet-5-5", "gpt-6.2-sol"),
}

# Serialize selection writes with settings writes so a model cannot be disabled
# between validation and saving a setting that uses it.
selection_lock = asyncio.Lock()
_refresh_lock = asyncio.Lock()


class ModelInUseError(Exception):
    """A requested removal would invalidate saved settings."""


async def _fetch_result(client: httpx.AsyncClient, provider: str, connection: Connection):
    try:
        return await fetch_models(client, provider, connection), None
    except httpx.HTTPStatusError as exc:
        return [], f"Model catalogue returned HTTP {exc.response.status_code}"
    except httpx.TimeoutException:
        return [], "Model catalogue request timed out"
    except (httpx.RequestError, httpx.InvalidURL):
        return [], "Could not reach the model catalogue"
    except (ValueError, KeyError, TypeError, AttributeError):
        return [], "Invalid model catalogue response"


async def _enabled_rows(db: AsyncSession) -> list[EnabledModelDB]:
    result = await db.scalars(select(EnabledModelDB).order_by(EnabledModelDB.model_id))
    return list(result)


async def _model_usage(db: AsyncSession) -> dict[tuple[str, str], list[str]]:
    usage = defaultdict(list)
    global_config = await db.get(LLMConfigDB, 1)
    if global_config and global_config.provider and global_config.model_name:
        usage[global_config.provider, global_config.model_name].append("global")
    agents = await db.scalars(select(AgentLLMConfigDB).order_by(AgentLLMConfigDB.agent_type))
    for agent in agents:
        usage[agent.provider, agent.model_name].append(agent.agent_type)
    return usage


async def list_enabled_models(db: AsyncSession) -> dict[LLMProvider, list[EnabledModelResponse]]:
    rows = await _enabled_rows(db)
    usage = await _model_usage(db) if any(row.retired_at for row in rows) else {}
    defaults = {row.provider: row.model_id for row in rows if row.is_default}
    result = {provider: [] for provider in LLMProvider}
    for row in rows:
        item = EnabledModelResponse.model_validate(row)
        if row.retired_at:
            item.used_by = usage.get((row.provider, row.model_id), [])
            default_id = defaults.get(row.provider)
            if default_id != row.model_id:
                item.suggested_replacement = default_id
        result[LLMProvider(row.provider)].append(item)
    return result


async def refresh_models(
    db: AsyncSession, client: httpx.AsyncClient, provider_filter: LLMProvider | None = None,
) -> dict[str, ModelRefreshResponse]:
    # Keep refreshes ordered even if different providers finish at different times.
    async with _refresh_lock:
        connections = {
            provider.value: connection for provider in LLMProvider
            if (provider_filter is None or provider == provider_filter)
            and (connection := resolve_connection(provider.value)).source != "none"
        }
        listings = await asyncio.gather(*(
            _fetch_result(client, provider, connection) for provider, connection in connections.items()
        ))
        results = dict(zip(connections, listings))

        async with selection_lock:
            for provider, connection in connections.items():
                if connection != resolve_connection(provider):
                    results[provider] = ([], "Provider connection changed during refresh")
            now = datetime.now(timezone.utc)
            seen = {provider: set(ids) for provider, (ids, error) in results.items() if error is None}
            for row in await _enabled_rows(db):
                if row.provider not in seen:
                    continue
                if row.model_id in seen[row.provider]:
                    row.last_seen_at = now
                    row.retired_at = None
                elif row.retired_at is None:
                    row.retired_at = now

            await db.commit()
            enabled = await list_enabled_models(db)

        return {
            provider: ModelRefreshResponse(
                model_ids=ids,
                preferred_default=next(
                    (model_id for model_id in DEFAULT_MODEL_PREFERENCES[provider] if model_id in seen.get(provider, ())),
                    None,
                ),
                enabled_models=enabled[LLMProvider(provider)],
                error=error,
            )
            for provider, (ids, error) in results.items()
        }


async def replace_enabled_models(
    db: AsyncSession, provider: LLMProvider, request: EnabledModelsRequest
) -> list[EnabledModelResponse]:
    async with selection_lock:
        rows = await db.scalars(select(EnabledModelDB).where(EnabledModelDB.provider == provider.value))
        current = {row.model_id: row for row in rows}
        selected = {model.model_id: model for model in request.models}
        removed = set() if request.preserve_existing else current.keys() - selected.keys()
        default_model_id = request.default_model_id
        if request.preserve_existing:
            default_model_id = next((row.model_id for row in current.values() if row.is_default), default_model_id)
        if removed:
            usage = await _model_usage(db)
            conflicts = [
                f"{provider.value}/{model_id} is used by {', '.join(settings)}"
                for model_id in sorted(removed)
                if (settings := usage.get((provider.value, model_id)))
            ]
            if conflicts:
                raise ModelInUseError(". ".join(conflicts))

        for model_id, row in current.items():
            if model_id in removed:
                await db.delete(row)
            elif row.is_default and model_id != default_model_id:
                row.is_default = False
        # Release the unique default slot before setting the new default.
        await db.flush()

        now = datetime.now(timezone.utc)
        for model_id, selection in selected.items():
            row = current.get(model_id)
            if row is None:
                row = EnabledModelDB(provider=provider.value, model_id=model_id, source=selection.source)
                if selection.source == "fetched":
                    row.last_seen_at = now
                db.add(row)
            row.is_default = model_id == default_model_id

        await db.commit()
        return (await list_enabled_models(db))[provider]


async def add_manual_model(db: AsyncSession, provider: LLMProvider, model_id: str) -> EnabledModelResponse:
    async with selection_lock:
        if await db.get(EnabledModelDB, (provider.value, model_id)) is None:
            db.add(EnabledModelDB(provider=provider.value, model_id=model_id, source="manual"))
            await db.commit()
        models = (await list_enabled_models(db))[provider]
        return next(model for model in models if model.model_id == model_id)


async def require_enabled_model(db: AsyncSession, provider: LLMProvider, model_id: str | None) -> str:
    if model_id is None:
        model_id = await db.scalar(select(EnabledModelDB.model_id).where(
            EnabledModelDB.provider == provider.value, EnabledModelDB.is_default.is_(True),
        ))
        if model_id is None:
            raise ConfigurationError(f"Provider '{provider.value}' has no default model")
    elif await db.get(EnabledModelDB, (provider.value, model_id)) is None:
        raise ConfigurationError(f"Model '{model_id}' is not enabled for provider '{provider.value}'")
    return model_id
