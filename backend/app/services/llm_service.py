"""
LLM Service with Provider Factory Pattern.

This module provides centralized management of LLM provider configuration
and dynamic model instantiation for Pydantic-AI agents.
"""

import logging
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from pydantic_ai.models import Model
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider

from app.db_models import LLMConfigDB, AgentLLMConfigDB
from app.models import (
    LLMProvider, LLMConfigRequest, LLMConfigResponse,
    AgentType, AgentLLMConfigRequest, AgentLLMConfigResponse, AllLLMConfigsResponse
    )
from app.exceptions import ConfigurationError, NotConnectedError
from app.services.connections import resolve_connection
from app.services.model_catalog import require_enabled_model, selection_lock

logger = logging.getLogger(__name__)

async def get_current_llm_config(db: AsyncSession) -> LLMConfigDB:
    """
    Get the current LLM configuration from database.

    Args:
        db: Database session

    Returns:
        LLMConfigDB: Current configuration

    Raises:
        ConfigurationError: If configuration not found
    """
    try:
        result = await db.execute(select(LLMConfigDB).where(LLMConfigDB.id == 1))
        config = result.scalar_one_or_none()

        if config is None:
            logger.error("LLM configuration not found in database")
            raise NotConnectedError("No model selected. Connect a provider and choose a global model.")

        logger.debug(f"Retrieved LLM config: provider={config.provider}, model={config.model_name}")
        return config

    except ConfigurationError:
        raise
    except Exception as e:
        logger.error(f"Error retrieving LLM config: {e}", exc_info=True)
        raise ConfigurationError(
            "Failed to retrieve LLM configuration",
            details={"error": str(e)}
        )


async def update_llm_config(
    db: AsyncSession,
    config_request: LLMConfigRequest
) -> LLMConfigResponse:
    """
    Update the LLM configuration in database.

    Args:
        db: Database session
        config_request: New configuration values

    Returns:
        LLMConfigResponse: Updated configuration

    Raises:
        ConfigurationError: If update fails
    """
    async with selection_lock:
        try:
            current = await get_current_llm_config(db)
            requested_model = config_request.model_name
            if requested_model is None and current.provider == config_request.provider.value:
                requested_model = current.model_name
            model_name = await require_enabled_model(db, config_request.provider, requested_model)

            # Update configuration
            stmt = (
                update(LLMConfigDB)
                .where(LLMConfigDB.id == 1)
                .values(
                    provider=config_request.provider.value,
                    model_name=model_name,
                    updated_at=datetime.now(timezone.utc)
                )
            )

            await db.execute(stmt)
            await db.commit()

            # Fetch updated config
            updated_config = await get_current_llm_config(db)

            logger.info(
                f"Updated LLM config: provider={updated_config.provider}, "
                f"model={updated_config.model_name}"
            )

            return LLMConfigResponse(
                provider=LLMProvider(updated_config.provider),
                model_name=updated_config.model_name,
                updated_at=updated_config.updated_at
            )

        except ConfigurationError:
            raise
        except Exception as e:
            logger.error(f"Error updating LLM config: {e}", exc_info=True)
            await db.rollback()
            raise ConfigurationError(
                "Failed to update LLM configuration",
                details={"error": str(e)}
            )


async def get_llm_config_response(db: AsyncSession) -> LLMConfigResponse:
    """
    Get current LLM configuration as API response model.

    Args:
        db: Database session

    Returns:
        LLMConfigResponse: Current configuration for API response
    """
    config = await get_current_llm_config(db)

    return LLMConfigResponse(
        provider=config.provider,
        model_name=config.model_name,
        updated_at=config.updated_at
    )


# ============================================================================
# Per-Agent LLM Configuration (NEW)
# ============================================================================


async def get_agent_llm_config(
    db: AsyncSession,
    agent_type: "AgentType"
) -> "AgentLLMConfigDB | None":
    """
    Get LLM configuration for a specific agent type.

    Args:
        db: Database session
        agent_type: Type of agent

    Returns:
        AgentLLMConfigDB if configured and enabled, None if should use global config
    """
    from app.db_models import AgentLLMConfigDB
    from app.models import AgentType

    try:
        result = await db.execute(
            select(AgentLLMConfigDB).where(
                AgentLLMConfigDB.agent_type == agent_type.value,
                AgentLLMConfigDB.enabled == 1
            )
        )
        config = result.scalar_one_or_none()

        if config:
            logger.debug(
                f"Found agent-specific config for {agent_type.value}: "
                f"{config.provider}/{config.model_name}"
            )
        else:
            logger.debug(f"No agent-specific config for {agent_type.value}, will use global")

        return config

    except Exception as e:
        logger.error(f"Error retrieving agent LLM config: {e}", exc_info=True)
        return None


async def set_agent_llm_config(
    db: AsyncSession,
    config_request: "AgentLLMConfigRequest"
) -> "AgentLLMConfigResponse":
    """
    Create or update LLM configuration for a specific agent.

    Args:
        db: Database session
        config_request: Agent LLM configuration

    Returns:
        AgentLLMConfigResponse with created/updated config

    Raises:
        ConfigurationError: If validation fails
    """
    from app.db_models import AgentLLMConfigDB
    from app.models import AgentLLMConfigRequest, AgentLLMConfigResponse, AgentType

    async with selection_lock:
        try:
            model_name = await require_enabled_model(db, config_request.provider, config_request.model_name)

            # Check if config already exists
            result = await db.execute(
                select(AgentLLMConfigDB).where(
                    AgentLLMConfigDB.agent_type == config_request.agent_type.value
                )
            )
            existing_config = result.scalar_one_or_none()

            if existing_config:
                # Update existing config
                existing_config.provider = config_request.provider.value
                existing_config.model_name = model_name
                existing_config.max_tokens = config_request.max_tokens
                # Convert float temperature to string for storage
                existing_config.temperature = str(config_request.temperature) if config_request.temperature is not None else None
                existing_config.enabled = 1 if config_request.enabled else 0
                existing_config.updated_at = datetime.now(timezone.utc)

                logger.info(
                    f"Updated agent config for {config_request.agent_type.value}: "
                    f"{config_request.provider.value}/{model_name}"
                )
            else:
                # Create new config
                new_config = AgentLLMConfigDB(
                    agent_type=config_request.agent_type.value,
                    provider=config_request.provider.value,
                    model_name=model_name,
                    max_tokens=config_request.max_tokens,
                    temperature=str(config_request.temperature) if config_request.temperature is not None else None,
                    enabled=1 if config_request.enabled else 0
                )
                db.add(new_config)

                logger.info(
                    f"Created agent config for {config_request.agent_type.value}: "
                    f"{config_request.provider.value}/{model_name}"
                )

            await db.commit()

            # Fetch and return updated config
            result = await db.execute(
                select(AgentLLMConfigDB).where(
                    AgentLLMConfigDB.agent_type == config_request.agent_type.value
                )
            )
            updated_config = result.scalar_one()

            # Parse temperature back to float
            temperature_float = float(updated_config.temperature) if updated_config.temperature else None

            return AgentLLMConfigResponse(
                id=updated_config.id,
                agent_type=AgentType(updated_config.agent_type),
                provider=LLMProvider(updated_config.provider),
                model_name=updated_config.model_name,
                max_tokens=updated_config.max_tokens,
                temperature=temperature_float,
                enabled=bool(updated_config.enabled),
                created_at=updated_config.created_at,
                updated_at=updated_config.updated_at
            )

        except ConfigurationError:
            raise
        except Exception as e:
            logger.error(f"Error setting agent LLM config: {e}", exc_info=True)
            await db.rollback()
            raise ConfigurationError(
                "Failed to set agent LLM configuration",
                details={"error": str(e)}
            )


async def delete_agent_llm_config(
    db: AsyncSession,
    agent_type: "AgentType"
) -> bool:
    """
    Delete per-agent LLM configuration (agent will use global config).

    Args:
        db: Database session
        agent_type: Type of agent

    Returns:
        True if deleted, False if not found
    """
    from app.db_models import AgentLLMConfigDB
    from sqlalchemy import delete

    try:
        result = await db.execute(
            delete(AgentLLMConfigDB).where(
                AgentLLMConfigDB.agent_type == agent_type.value
            )
        )

        deleted = result.rowcount > 0
        if deleted:
            await db.commit()
            logger.info(f"Deleted agent config for {agent_type.value}, will use global config")
        else:
            logger.warning(f"No agent config found for {agent_type.value}")

        return deleted

    except Exception as e:
        logger.error(f"Error deleting agent LLM config: {e}", exc_info=True)
        await db.rollback()
        return False


async def get_all_llm_configs(db: AsyncSession) -> "AllLLMConfigsResponse":
    """
    Get all LLM configurations (global + per-agent).

    Args:
        db: Database session

    Returns:
        AllLLMConfigsResponse with global and agent configs
    """
    from app.db_models import AgentLLMConfigDB
    from app.models import AllLLMConfigsResponse, AgentType, AgentLLMConfigResponse

    # Get global config
    global_response = await get_llm_config_response(db)

    # Get all agent configs
    result = await db.execute(select(AgentLLMConfigDB))
    agent_configs_db = result.scalars().all()

    agent_configs = {}
    for config in agent_configs_db:
        # Parse temperature back to float
        temperature_float = float(config.temperature) if config.temperature else None

        agent_configs[AgentType(config.agent_type)] = AgentLLMConfigResponse(
            id=config.id,
            agent_type=AgentType(config.agent_type),
            provider=LLMProvider(config.provider),
            model_name=config.model_name,
            max_tokens=config.max_tokens,
            temperature=temperature_float,
            enabled=bool(config.enabled),
            created_at=config.created_at,
            updated_at=config.updated_at
        )

    # Determine which agents use custom vs global
    all_agents = list(AgentType)
    agents_with_overrides = [agent for agent, config in agent_configs.items() if config.enabled]
    agents_using_global = [a for a in all_agents if a not in agents_with_overrides]

    return AllLLMConfigsResponse(
        global_config=global_response,
        agent_configs=agent_configs,
        agents_with_overrides=agents_with_overrides,
        agents_using_global=agents_using_global
    )


async def validate_model_connection(db: AsyncSession, agent_type: AgentType | None = None):
    """Resolve the model settings and check that a connection is configured locally."""
    override = await get_agent_llm_config(db, agent_type) if agent_type is not None else None
    config = override if override is not None else await get_current_llm_config(db)
    provider = config.provider
    if not provider or not config.model_name:
        raise NotConnectedError("No model selected. Connect a provider and choose a global model.", provider)
    connection = resolve_connection(provider)

    if provider == "cliproxy":
        configured = connection.source != "none" and bool(connection.base_url)
    else:
        configured = bool(connection.api_key)
    if not configured:
        raise NotConnectedError(f"Connection for provider '{provider}' is not configured", provider)
    return config, connection


async def resolve_model(db: AsyncSession, agent_type: AgentType | None = None) -> Model:
    """Build a model from the enabled override or global model and its shared connection."""
    config, connection = await validate_model_connection(db, agent_type)
    provider = config.provider

    try:
        if provider == "google":
            return GoogleModel(config.model_name, provider=GoogleProvider(api_key=connection.api_key))
        if provider == "openrouter":
            return OpenAIChatModel(config.model_name, provider=OpenRouterProvider(api_key=connection.api_key))
        if provider == "anthropic":
            return AnthropicModel(config.model_name, provider=AnthropicProvider(api_key=connection.api_key))
        if provider == "openai":
            return OpenAIChatModel(
                config.model_name,
                provider=OpenAIProvider(api_key=connection.api_key, base_url="https://api.openai.com/v1"),
            )

        # Local OpenAI-compatible servers may not require authentication.
        return OpenAIChatModel(
            config.model_name,
            provider=OpenAIProvider(
                api_key=connection.api_key or "not-needed",
                base_url=connection.base_url,
            ),
        )
    except Exception as exc:
        logger.error("Error creating model for provider '%s': %s", provider, type(exc).__name__)
        raise ConfigurationError(
            f"Failed to create model for provider '{provider}'",
            details={"provider": provider, "model": config.model_name},
        ) from exc
