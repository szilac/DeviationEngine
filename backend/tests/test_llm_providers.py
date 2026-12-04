"""Tests for new Anthropic and OpenAI LLM provider integration."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


def test_llm_provider_has_anthropic():
    from app.models import LLMProvider
    assert LLMProvider.ANTHROPIC == "anthropic"


def test_llm_provider_has_openai():
    from app.models import LLMProvider
    assert LLMProvider.OPENAI == "openai"


def test_available_models_response_has_anthropic_and_openai():
    from app.models import AvailableModelsResponse
    resp = AvailableModelsResponse(
        google=["gemini-2.5-flash"],
        openrouter=["openai/gpt-4o"],
        ollama=["llama3.2:3b"],
        anthropic=["claude-sonnet-4-5"],
        openai=["gpt-4o"],
        cliproxy=["gpt-4o"],
    )
    assert "claude-sonnet-4-5" in resp.anthropic
    assert "gpt-4o" in resp.openai


def test_available_models_has_anthropic_models():
    from app.services.llm_service import AVAILABLE_MODELS
    assert "anthropic" in AVAILABLE_MODELS
    assert len(AVAILABLE_MODELS["anthropic"]) > 0


def test_available_models_has_openai_models():
    from app.services.llm_service import AVAILABLE_MODELS
    assert "openai" in AVAILABLE_MODELS
    assert len(AVAILABLE_MODELS["openai"]) > 0


def test_available_models_openrouter_no_duplicates():
    from app.services.llm_service import AVAILABLE_MODELS
    openrouter_models = AVAILABLE_MODELS["openrouter"]
    assert len(openrouter_models) == len(set(openrouter_models)), \
        "openrouter AVAILABLE_MODELS contains duplicate entries"


@pytest.mark.asyncio
async def test_create_model_raises_on_missing_anthropic_key(
    db_session: AsyncSession, monkeypatch
):
    from app.db_models import LLMConfigDB
    from app.services.llm_service import resolve_model
    from app.exceptions import ConfigurationError

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    config = LLMConfigDB(
        id=1,
        provider="anthropic",
        model_name="claude-sonnet-4-5",
    )
    db_session.add(config)
    await db_session.commit()

    with pytest.raises(ConfigurationError, match="anthropic"):
        await resolve_model(db_session)


@pytest.mark.asyncio
async def test_create_model_raises_on_missing_openai_key(
    db_session: AsyncSession, monkeypatch
):
    from app.db_models import LLMConfigDB
    from app.services.llm_service import resolve_model
    from app.exceptions import ConfigurationError

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    config = LLMConfigDB(
        id=1,
        provider="openai",
        model_name="gpt-4o",
    )
    db_session.add(config)
    await db_session.commit()

    with pytest.raises(ConfigurationError, match="openai"):
        await resolve_model(db_session)
