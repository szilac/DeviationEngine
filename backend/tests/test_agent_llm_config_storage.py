"""Agent LLM overrides must save for every provider/agent the API accepts."""

import pytest
from sqlalchemy import select

from app.db_models import AgentLLMConfigDB
from app.models import AgentLLMConfigRequest, AgentType, LLMProvider
from app.services import llm_service


@pytest.mark.asyncio
async def test_every_provider_and_agent_can_be_saved(db_session):
    for agent in AgentType:
        for provider in LLMProvider:
            request = AgentLLMConfigRequest(
                agent_type=agent,
                provider=provider,
                model_name=llm_service.AVAILABLE_MODELS[provider.value][0],
                enabled=True,
            )
            saved = await llm_service.set_agent_llm_config(db_session, request)
            assert (saved.agent_type, saved.provider) == (agent, provider)
