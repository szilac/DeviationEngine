"""Job SSE replays durable state and follows generation to completion."""

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import llm_service
from tests.api.generation_helpers import REQUEST, event_payloads


@pytest.mark.asyncio
async def test_sse_replays_running_job_and_streams_actual_stage_changes(
    llm_config, job_db, mocked_agents, monkeypatch
):
    entered = asyncio.Event()
    release = asyncio.Event()
    replayed = asyncio.Event()
    accepted = asyncio.Event()
    real_model = llm_service.resolve_model

    async def resolve(db, agent_type):
        model = await real_model(db, agent_type)
        if agent_type.value == "historian":
            request = model.request

            async def block(*args, **kwargs):
                assert accepted.is_set(), "The historian was called before the 202 response"
                entered.set()
                await release.wait()
                return await request(*args, **kwargs)

            monkeypatch.setattr(model, "request", block)
        return model

    async def watch_sse(scope, receive, send):
        async def watch(message):
            if scope["path"].endswith("/events") and b"data: " in message.get("body", b""):
                replayed.set()
            await send(message)
            if scope["path"] == "/api/generate-timeline" and b'"job_id"' in message.get("body", b""):
                accepted.set()

        await app(scope, receive, watch)

    monkeypatch.setattr(llm_service, "resolve_model", resolve)
    transport = ASGITransport(app=watch_sse)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        async with asyncio.timeout(5):
            submission = await client.post(
                "/api/generate-timeline", json={**REQUEST, "narrative_mode": "advanced_omniscient"}
            )
            assert submission.status_code == 202, submission.text
            job_id = submission.json()["job_id"]
            sse = None
            try:
                await entered.wait()
                sse = asyncio.create_task(client.get(f"/api/jobs/{job_id}/events"))
                await replayed.wait()
                release.set()
                messages = event_payloads(await sse)
            finally:
                release.set()
                if sse and not sse.done():
                    sse.cancel()
                    await asyncio.gather(sse, return_exceptions=True)

    replay = messages[0]["job"]
    assert replay["status"] == "running"
    assert replay["stages"]["context"]["status"] == "completed"
    assert replay["stages"]["historian"]["status"] == "running"
    events = [(message.get("step"), message.get("status")) for message in messages[1:]]
    historian_done = events.index(("historian", "completed"))
    storyteller_start = events.index(("storyteller", "running"))
    storyteller_done = events.index(("storyteller", "completed"))
    assert historian_done < storyteller_start < storyteller_done
    assert messages[-1]["job"]["status"] == "succeeded"
