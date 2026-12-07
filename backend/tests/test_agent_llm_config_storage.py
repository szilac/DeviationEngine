"""Agent LLM overrides must save for every provider/agent the API accepts."""

import pytest

from app.models import AgentLLMConfigRequest, AgentType, LLMProvider
from app.services import llm_service, model_catalog


@pytest.mark.asyncio
async def test_every_provider_and_agent_can_be_saved(db_session):
    model_id = "enabled-model"
    for provider in LLMProvider:
        await model_catalog.add_manual_model(db_session, provider, model_id)

    for agent in AgentType:
        for provider in LLMProvider:
            request = AgentLLMConfigRequest(
                agent_type=agent,
                provider=provider,
                model_name=model_id,
                enabled=True,
            )
            saved = await llm_service.set_agent_llm_config(db_session, request)
            assert (saved.agent_type, saved.provider) == (agent, provider)
