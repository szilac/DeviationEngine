"""Tests for new Anthropic and OpenAI LLM provider integration."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


def test_llm_provider_has_anthropic():
    from app.models import LLMProvider
    assert LLMProvider.ANTHROPIC == "anthropic"


def test_llm_provider_has_openai():
    from app.models import LLMProvider
    assert LLMProvider.OPENAI == "openai"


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
