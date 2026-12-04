"""Public API coverage for persisted generation and recovery."""

import asyncio
from types import SimpleNamespace

import pytest

from app.services import llm_service, vector_store_service
from tests.api.generation_helpers import (
    OUTPUTS, REQUEST, async_terminal_job, event_payloads, result_response, terminal_job,
)


def test_generation_admission_returns_a_job(llm_config, job_client, mocked_agents):
    response = job_client.post("/api/generate-timeline", json={**REQUEST, "narrative_mode": "none"})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    job = terminal_job(job_client, job_id)
    assert job["kind"] == "generate-timeline"
    assert job["status"] == "succeeded", job


def test_full_context_with_no_corpus_coverage_is_rejected_at_admission(
    llm_config, job_client, mocked_agents, monkeypatch,
):
    from app.services.history_service import get_history_service

    monkeypatch.setattr(get_history_service(), "get_available_periods", lambda: [{"start": 1, "end": 10}])
    response = job_client.post("/api/generate-timeline", json={**REQUEST, "context_mode": "full"})
    assert response.status_code == 400, response.text
    assert job_client.get("/api/jobs").json() == []


def test_retry_of_failed_job_reuses_completed_context(llm_config, job_client, mocked_agents, monkeypatch):
    from app.services import generation_jobs

    history = generation_jobs.get_history_service()
    fetch = history.get_context_for_deviation
    result = []
    fail = True
    real_model = llm_service.resolve_model

    async def context(*args, **kwargs):
        context_text = await fetch(*args, **kwargs)
        result.append(context_text)
        return context_text

    async def resolve(db, agent_type):
        model = await real_model(db, agent_type)
        if agent_type.value == "historian":
            request = model.request

            async def fail_until_retry(*args, **kwargs):
                if fail:
                    raise RuntimeError("The mock historian is unavailable")
                return await request(*args, **kwargs)

            monkeypatch.setattr(model, "request", fail_until_retry)
        return model

    monkeypatch.setattr(history, "get_context_for_deviation", context)
    monkeypatch.setattr(llm_service, "resolve_model", resolve)
    response = job_client.post("/api/generate-timeline", json={**REQUEST, "narrative_mode": "none"})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    failed = terminal_job(job_client, job_id)
    assert failed["status"] == "failed"
    assert failed["stages"]["context"]["status"] == "completed"
    assert failed["stages"]["historian"]["status"] == "failed"
    assert failed["error"]["code"] == "generation_failed"
    assert "Failed to generate timeline" in failed["error"]["message"]
    assert not failed["generation_id"]
    assert len(result) == 1

    fail = False
    retry = job_client.post(f"/api/jobs/{job_id}/retry")
    assert retry.status_code == 202, retry.text
    job = terminal_job(job_client, job_id)
    assert job["status"] == "succeeded", job
    assert job["attempt_count"] == 2
    assert job["stages"]["context"] == failed["stages"]["context"]
    assert len(result) == 1
    assert job_client.post(f"/api/jobs/{job_id}/retry").status_code == 409


@pytest.mark.asyncio
async def test_double_submit_makes_one_paid_attempt_and_reuses_finished_result(
    llm_config, async_job_client, mocked_agents, monkeypatch
):
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []
    real_model = llm_service.resolve_model

    async def resolve(db, agent_type):
        model = await real_model(db, agent_type)
        request = model.request

        async def count(*args, **kwargs):
            calls.append(agent_type.value)
            if agent_type.value == "historian":
                entered.set()
                await release.wait()
            return await request(*args, **kwargs)

        monkeypatch.setattr(model, "request", count)
        return model

    monkeypatch.setattr(llm_service, "resolve_model", resolve)
    body = {**REQUEST, "narrative_mode": "none"}
    headers = {"Idempotency-Key": "twice"}
    try:
        async with asyncio.timeout(5):
            first, second = await asyncio.gather(*(
                async_job_client.post("/api/generate-timeline", json=body, headers=headers)
                for _ in range(2)
            ))
            assert first.status_code == second.status_code == 202, (first.text, second.text)
            assert first.json() == second.json()
            job_id = first.json()["job_id"]
            await entered.wait()
            running = (await async_job_client.get("/api/jobs", params={"status": "running"})).json()
            assert [job["id"] for job in running] == [job_id]
            assert running[0]["stages"]["historian"]["status"] == "running"
            assert not running[0]["generation_id"]
    finally:
        release.set()

    job = await async_terminal_job(async_job_client, job_id)
    assert job["status"] == "succeeded", job
    assert job["attempt_count"] == 1
    assert calls == ["historian", "world_state_extractor"]
    finished = await async_job_client.post("/api/generate-timeline", json=body, headers=headers)
    assert finished.status_code == 202
    assert finished.json() == first.json()
    assert (await async_job_client.get("/api/jobs")).json() == [job]
    assert calls == ["historian", "world_state_extractor"]

    conflict = await async_job_client.post(
        "/api/generate-timeline", json={**body, "simulation_years": 21}, headers=headers
    )
    assert conflict.status_code == 409, conflict.text
    assert (await async_job_client.get("/api/jobs")).json() == [job]


@pytest.mark.asyncio
async def test_explicit_retry_resumes_storyteller_after_interruption(
    llm_config, async_job_client, mocked_agents, monkeypatch
):
    from app.services import generation_jobs

    storyteller_started = asyncio.Event()
    calls = []
    real_model = llm_service.resolve_model

    async def resolve(db, agent_type):
        model = await real_model(db, agent_type)
        request = model.request

        async def count(*args, **kwargs):
            name = agent_type.value
            calls.append(name)
            if name == "storyteller" and calls.count(name) == 1:
                storyteller_started.set()
                await asyncio.Event().wait()
            return await request(*args, **kwargs)

        monkeypatch.setattr(model, "request", count)
        return model

    monkeypatch.setattr(llm_service, "resolve_model", resolve)
    response = await async_job_client.post(
        "/api/generate-timeline", json={**REQUEST, "narrative_mode": "advanced_omniscient"}
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    async with asyncio.timeout(5):
        await storyteller_started.wait()
        running = (await async_job_client.get(f"/api/jobs/{job_id}")).json()
        assert running["status"] == "running"
        assert running["stages"]["historian"]["status"] == "completed"
        assert running["stages"]["storyteller"]["status"] == "running"
        task = generation_jobs.tasks[job_id]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await generation_jobs.interrupt_jobs()

    interrupted = (await async_job_client.get(f"/api/jobs/{job_id}")).json()
    assert interrupted["status"] == "interrupted"
    assert interrupted["attempt_count"] == 1
    assert interrupted["stages"]["historian"] == running["stages"]["historian"]
    assert calls == ["historian", "storyteller"]
    replay = event_payloads(await async_job_client.get(f"/api/jobs/{job_id}/events"))
    assert replay[-1]["job"] == interrupted

    retry = await async_job_client.post(f"/api/jobs/{job_id}/retry")
    assert retry.status_code in {200, 202}, retry.text
    assert retry.json()["id"] == job_id
    job = await async_terminal_job(async_job_client, job_id)
    assert job["status"] == "succeeded", job
    assert job["attempt_count"] == 2
    assert job["stages"]["historian"] == running["stages"]["historian"]
    assert calls == ["historian", "storyteller", "storyteller", "world_state_extractor"]
    timeline = (await async_job_client.get(f"/api/timeline/{job['timeline_id']}")).json()
    [generation] = timeline["generations"]
    assert generation["id"] == job["generation_id"]
    assert generation["narrative_prose"] == OUTPUTS["storyteller"]["narrative_prose"]


@pytest.mark.asyncio
async def test_save_is_readable_while_world_state_and_indexing_run_and_after_they_fail(
    llm_config, async_job_client, mocked_agents, monkeypatch
):
    from app.agents import world_state_extractor_agent

    extraction_started = asyncio.Event()
    index_started = asyncio.Event()
    release_extraction = asyncio.Event()
    release_indexing = asyncio.Event()

    async def extraction(*args, **kwargs):
        extraction_started.set()
        await release_extraction.wait()
        raise RuntimeError("extraction fail")

    async def indexing(**kwargs):
        index_started.set()
        await release_indexing.wait()
        raise RuntimeError("indexing fail")

    monkeypatch.setattr(world_state_extractor_agent, "extract_world_state", extraction)
    monkeypatch.setattr(
        vector_store_service, "get_vector_store_service",
        lambda: SimpleNamespace(enabled=True, index_generation_background=indexing),
    )
    response = await async_job_client.post(
        "/api/generate-timeline", json={**REQUEST, "narrative_mode": "none"}
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    async with asyncio.timeout(5):
        try:
            for stage, entered, release in (
                ("world_state", extraction_started, release_extraction),
                ("indexing", index_started, release_indexing),
            ):
                await entered.wait()
                job = (await async_job_client.get(f"/api/jobs/{job_id}")).json()
                assert job["stages"]["save"]["status"] == "completed"
                assert job["stages"][stage]["status"] == "running"
                timeline = await async_job_client.get(f"/api/timeline/{job['timeline_id']}")
                assert timeline.status_code == 200, timeline.text
                [generation] = timeline.json()["generations"]
                assert generation["id"] == job["generation_id"]
                assert generation["key_figures"] == OUTPUTS["historian"]["key_figures"]
                release.set()
        finally:
            release_extraction.set()
            release_indexing.set()

    job = await async_terminal_job(async_job_client, job_id)
    assert job["status"] == "succeeded", job
    assert job["stages"]["world_state"]["status"] == "failed"
    assert job["stages"]["indexing"]["status"] == "failed"
    assert (await async_job_client.get(f"/api/timeline/{job['timeline_id']}")).json()["generations"] == [generation]


@pytest.mark.parametrize("kind,agent", [
    ("generate-timeline", "historian"),
    ("extend-timeline", "historian"),
    ("generate-skeleton", "skeleton"),
    ("generate-from-skeleton", "skeleton_historian"),
    ("generate-extension-skeleton", "skeleton"),
    ("extend-from-skeleton", "skeleton_historian"),
])
def test_each_generation_job_persists_results_and_stage_progress(
    llm_config, job_client, mocked_agents, timeline_with_generation, kind, agent
):
    timeline_id = timeline_with_generation.id
    create = {**REQUEST, "narrative_mode": "advanced_omniscient"}
    extension = {"timeline_id": timeline_id, "additional_years": 10,
                 "narrative_mode": "advanced_omniscient", "context_mode": "full"}
    body = extension if kind in {"extend-timeline", "generate-extension-skeleton"} else create
    if kind in {"generate-from-skeleton", "extend-from-skeleton"}:
        draft_kind, draft_body = (
            ("generate-skeleton", create) if kind == "generate-from-skeleton"
            else ("generate-extension-skeleton", extension)
        )
        draft = job_client.post(f"/api/{draft_kind}", json=draft_body)
        assert draft.status_code == 202, draft.text
        skeleton_id = terminal_job(job_client, draft.json()["job_id"])["skeleton_id"]
        approval = job_client.post(f"/api/skeleton/{skeleton_id}/approve")
        assert approval.status_code == 200, approval.text
        body = {"skeleton_id": skeleton_id, "narrative_mode": "advanced_omniscient", "context_mode": "full"}
        if kind == "extend-from-skeleton":
            body["timeline_id"] = timeline_id

    response = job_client.post(f"/api/{kind}", json=body)
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    job = terminal_job(job_client, job_id)
    result = result_response(job_client, job).json()
    assert job["kind"] == kind
    assert job["attempt_count"] == 1

    events = event_payloads(job_client.get(f"/api/jobs/{job_id}/events"))
    assert events[-1]["job"] == job
    if agent == "skeleton":
        assert result["id"] == job["skeleton_id"]
        assert result["context_mode"] == "full"
        assert len(result["events"]) == 15
        expected_stages = ["context", agent, "save"]
    else:
        assert result["id"] == job["timeline_id"]
        generation = result["generations"][-1]
        assert generation["id"] == job["generation_id"]
        assert generation["key_figures"] == OUTPUTS[agent]["key_figures"]
        assert generation["narrative_prose"] == OUTPUTS["storyteller"]["narrative_prose"]
        assert generation["context_mode_requested"] == generation["context_mode_used"] == "full"
        expected_stages = ["context", agent, "storyteller", "save", "world_state", "indexing"]
    assert list(job["stages"]) == expected_stages
    previous_finish = None
    for stage_name in expected_stages:
        stage = job["stages"][stage_name]
        if stage_name == "indexing":
            assert stage["status"] in {"completed", "skipped"}
            continue
        assert stage["status"] == "completed", job
        if previous_finish:
            assert previous_finish <= stage["started_at"]
        assert stage["started_at"] <= stage["finished_at"]
        previous_finish = stage["finished_at"]


@pytest.mark.asyncio
async def test_post_generate_from_skeleton_rechecks_approval_before_job_start(
    llm_config, async_job_client, mocked_agents, monkeypatch,
):
    from app.services import generation_jobs

    draft = await async_job_client.post("/api/generate-skeleton", json={**REQUEST, "narrative_mode": "none"})
    draft_job = await async_terminal_job(async_job_client, draft.json()["job_id"])
    path = f"/api/skeleton/{draft_job['skeleton_id']}"
    skeleton = (await async_job_client.get(path)).json()
    approved = await async_job_client.post(f"{path}/approve")
    assert approved.status_code == 200

    release = asyncio.Event()
    real_run = generation_jobs.run

    async def delayed_run(job_id):
        await release.wait()
        await real_run(job_id)

    model_calls = []
    real_model = llm_service.resolve_model

    async def track_model(db, agent_type):
        model_calls.append(agent_type.value)
        return await real_model(db, agent_type)

    monkeypatch.setattr(generation_jobs, "run", delayed_run)
    monkeypatch.setattr(llm_service, "resolve_model", track_model)
    try:
        # Even callers that omit revision are pinned to the approval at admission.
        report = await async_job_client.post("/api/generate-from-skeleton", json={
            "skeleton_id": skeleton["id"], "narrative_mode": "none",
        })
        assert report.status_code == 202, report.text
        edited = await async_job_client.put(f"{path}/events", json={
            "events_update": [{**skeleton["events"][0], "description": "Changed while queued."}],
        })
        assert edited.status_code == 200
        assert (await async_job_client.post(f"{path}/approve")).status_code == 200
    finally:
        release.set()

    job = await async_terminal_job(async_job_client, report.json()["job_id"])
    assert job["status"] == "failed"
    assert job["error"]["code"] == "draft_changed"
    assert model_calls == []
