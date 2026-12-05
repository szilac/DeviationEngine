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
@pytest.mark.parametrize("kind,agent", [
    ("generate-timeline", "historian"),
    ("extend-timeline", "historian"),
    ("generate-from-skeleton", "skeleton_historian"),
    ("extend-from-skeleton", "skeleton_historian"),
])
async def test_save_is_readable_while_world_state_and_indexing_run_and_after_they_fail(
    llm_config, async_job_client, mocked_agents, monkeypatch, timeline_with_generation, kind, agent,
):
    from app.agents import world_state_extractor_agent

    timeline_id = timeline_with_generation.id
    creation = {**REQUEST, "narrative_mode": "advanced_omniscient", "context_mode": "full"}
    extension = {"timeline_id": timeline_id, "additional_years": 10,
                 "narrative_mode": "advanced_omniscient", "context_mode": "full"}
    body = extension if kind == "extend-timeline" else creation
    if kind in {"generate-from-skeleton", "extend-from-skeleton"}:
        draft_kind, draft_body = (
            ("generate-skeleton", creation) if kind == "generate-from-skeleton"
            else ("generate-extension-skeleton", extension)
        )
        draft = await async_job_client.post(f"/api/{draft_kind}", json=draft_body)
        assert draft.status_code == 202, draft.text
        draft_job = await async_terminal_job(async_job_client, draft.json()["job_id"])
        assert draft_job["status"] == "succeeded", draft_job
        skeleton_id = draft_job["skeleton_id"]
        approval = await async_job_client.post(f"/api/skeleton/{skeleton_id}/approve")
        assert approval.status_code == 200, approval.text
        body = {"skeleton_id": skeleton_id}
        if kind == "extend-from-skeleton":
            body["timeline_id"] = timeline_id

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
    response = await async_job_client.post(f"/api/{kind}", json=body)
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
                generation = timeline.json()["generations"][-1]
                assert generation["id"] == job["generation_id"]
                assert generation["key_figures"] == OUTPUTS[agent]["key_figures"]
                assert generation["report_model_provider"] == "google"
                assert generation["report_model_name"] == "gemini-pro"
                assert generation["narrative_model_provider"] == "google"
                assert generation["narrative_model_name"] == "gemini-pro"
                assert generation["narrative_prose"] == OUTPUTS["storyteller"]["narrative_prose"]
                assert generation["context_mode_requested"] == generation["context_mode_used"] == "full"
                release.set()
        finally:
            release_extraction.set()
            release_indexing.set()

    job = await async_terminal_job(async_job_client, job_id)
    assert job["status"] == "succeeded", job
    assert job["stages"]["world_state"]["status"] == "failed"
    assert job["stages"]["indexing"]["status"] == "failed"
    timeline = await async_job_client.get(f"/api/timeline/{job['timeline_id']}")
    assert timeline.json()["generations"][-1] == generation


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


def test_post_extend_from_skeleton_rejects_stale_draft_at_admission(
    llm_config, job_client, mocked_agents, timeline_with_generation,
):
    timeline_id = timeline_with_generation.id
    extension = {"timeline_id": timeline_id, "additional_years": 10,
                 "narrative_mode": "none", "context_mode": "full"}
    draft = job_client.post("/api/generate-extension-skeleton", json=extension)
    skeleton_id = terminal_job(job_client, draft.json()["job_id"])["skeleton_id"]
    assert job_client.post(f"/api/skeleton/{skeleton_id}/approve").status_code == 200
    winner = job_client.post("/api/extend-timeline", json=extension)
    assert terminal_job(job_client, winner.json()["job_id"])["status"] == "succeeded"

    response = job_client.post("/api/extend-from-skeleton", json={
        "timeline_id": timeline_id, "skeleton_id": skeleton_id,
    })
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "stale_draft"
    assert response.json()["message"] == (
        "This timeline was extended since the draft was made — create a new draft"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("from_draft", [False, True])
@pytest.mark.parametrize("race_stage", ["admission", "queued", "save"])
async def test_post_extension_rejects_stale_parent_after_another_extension_lands(
    llm_config, async_job_client, mocked_agents, monkeypatch, timeline_with_generation,
    from_draft, race_stage,
):
    from app.services import generation_jobs

    client = async_job_client
    timeline_id = timeline_with_generation.id
    extension = {"timeline_id": timeline_id, "additional_years": 10,
                 "narrative_mode": "none", "context_mode": "full"}
    endpoint, body = "/api/extend-timeline", extension
    if from_draft:
        draft = await client.post("/api/generate-extension-skeleton", json=extension)
        skeleton_id = (await async_terminal_job(client, draft.json()["job_id"]))["skeleton_id"]
        assert (await client.post(f"/api/skeleton/{skeleton_id}/approve")).status_code == 200
        endpoint = "/api/extend-from-skeleton"
        body = {"timeline_id": timeline_id, "skeleton_id": skeleton_id}

    entered, release = asyncio.Event(), asyncio.Event()
    real_run = generation_jobs.run
    real_validate = llm_service.validate_model_connection
    real_resolve = llm_service.resolve_model
    model_calls = []

    async def pause_first():
        if not entered.is_set():
            entered.set()
            await release.wait()

    async def run(job_id):
        if race_stage == "queued":
            await pause_first()
        await real_run(job_id)

    async def validate(*args, **kwargs):
        if race_stage == "admission":
            await pause_first()
        return await real_validate(*args, **kwargs)

    async def resolve(db, agent_type):
        model = await real_resolve(db, agent_type)
        request = model.request

        async def record(*args, **kwargs):
            if agent_type.value in {"historian", "skeleton_historian"}:
                model_calls.append(agent_type.value)
                if race_stage == "save":
                    await pause_first()
            return await request(*args, **kwargs)

        monkeypatch.setattr(model, "request", record)
        return model

    monkeypatch.setattr(generation_jobs, "run", run)
    monkeypatch.setattr(llm_service, "validate_model_connection", validate)
    monkeypatch.setattr(llm_service, "resolve_model", resolve)
    losing_request = asyncio.create_task(client.post(endpoint, json=body))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        winner = await client.post("/api/extend-timeline", json={**extension, "additional_years": 3})
        winner_job = await async_terminal_job(client, winner.json()["job_id"])
        assert winner_job["status"] == "succeeded", winner_job
    finally:
        release.set()
        loser = await losing_request

    if race_stage == "admission":
        assert loser.status_code == 409, loser.text
        error = loser.json()
    else:
        assert loser.status_code == 202, loser.text
        job = await async_terminal_job(client, loser.json()["job_id"])
        assert job["status"] == "failed", job
        assert job["stages"][race_stage if race_stage == "save" else "context"]["status"] == "failed"
        assert job["generation_id"] is None
        error = job["error"]
    assert error["code"] == "stale_draft"
    assert error["message"] == (
        "This timeline was extended since the draft was made — create a new draft"
        if from_draft else
        "This timeline was extended since this extension was submitted — submit it again"
    )
    assert len(model_calls) == (2 if race_stage == "save" else 1)
    timeline = (await client.get(f"/api/timeline/{timeline_id}")).json()
    assert [(g["start_year"], g["end_year"]) for g in timeline["generations"]] == [(0, 10), (10, 13)]


@pytest.mark.asyncio
@pytest.mark.parametrize("from_draft", [False, True])
async def test_post_extension_follows_the_latest_generation_years_by_order(
    llm_config, async_job_client, mocked_agents, db_session, timeline_with_generation, from_draft,
):
    client = async_job_client
    timeline_id = timeline_with_generation.id
    extension = {"timeline_id": timeline_id, "additional_years": 3,
                 "narrative_mode": "none", "context_mode": "full"}
    first = await client.post("/api/extend-timeline", json=extension)
    first_job = await async_terminal_job(client, first.json()["job_id"])
    assert first_job["status"] == "succeeded", first_job

    # Imported timelines can have an earlier generation with a greater end year.
    timeline_with_generation.generations[0].end_year = 20
    timeline_with_generation.generations[0].period_years = 20
    await db_session.commit()

    endpoint, body = "/api/extend-timeline", extension
    if from_draft:
        draft = await client.post("/api/generate-extension-skeleton", json=extension)
        draft_job = await async_terminal_job(client, draft.json()["job_id"])
        assert draft_job["status"] == "succeeded", draft_job
        skeleton_id = draft_job["skeleton_id"]
        approval = await client.post(f"/api/skeleton/{skeleton_id}/approve")
        assert approval.status_code == 200, approval.text
        assert approval.json()["extension_start_year"] == 13
        endpoint = "/api/extend-from-skeleton"
        body = {"timeline_id": timeline_id, "skeleton_id": skeleton_id}

    response = await client.post(endpoint, json=body)
    job = await async_terminal_job(client, response.json()["job_id"])
    assert job["status"] == "succeeded", job
    timeline = (await client.get(f"/api/timeline/{timeline_id}")).json()
    saved = timeline["generations"][-1]
    assert saved["id"] == job["generation_id"]
    assert (saved["start_year"], saved["end_year"]) == (13, 16)


@pytest.mark.asyncio
@pytest.mark.parametrize("with_report", [False, True])
async def test_post_extend_timeline_rejects_legacy_checkpoint_with_wrong_years(
    llm_config, async_job_client, mocked_agents, monkeypatch, db_session,
    timeline_with_generation, with_report,
):
    from app.db_models import GenerationJobDB
    from app.models import StructuredReport
    from app.services import generation_jobs

    client = async_job_client
    extension = {"timeline_id": timeline_with_generation.id, "additional_years": 3,
                 "narrative_mode": "none", "context_mode": "full"}
    first = await client.post("/api/extend-timeline", json=extension)
    first_job = await async_terminal_job(client, first.json()["job_id"])
    assert first_job["status"] == "succeeded", first_job
    timeline_with_generation.generations[0].end_year = 20
    timeline_with_generation.generations[0].period_years = 20
    await db_session.commit()

    run = generation_jobs.run

    async def keep_queued(_job_id):
        pass

    monkeypatch.setattr(generation_jobs, "run", keep_queued)
    response = await client.post("/api/extend-timeline", json=extension)
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    queued = await db_session.get(GenerationJobDB, job_id)
    outputs = {"context": {
        "historical_context": "Legacy context for the period starting at year 20",
        "decision": queued.request["context_mode"],
        "prior": None,
    }}
    completed = {"context"}
    if with_report:
        report = StructuredReport(
            start_year=20, end_year=23, period_years=3, report_order=3, **OUTPUTS["historian"],
        )
        outputs["historian"] = {
            "result": report.model_dump(mode="json"),
            "state": {"basic_narrative": None, "model_details": ["google", "gemini-pro"]},
        }
        completed.add("historian")
    queued.stage_outputs = outputs
    queued.stages = {
        name: {**stage, "status": "completed"} if name in completed else stage
        for name, stage in queued.stages.items()
    }
    await db_session.commit()

    model_calls = []
    resolve = llm_service.resolve_model

    async def track_model(db, agent_type):
        model_calls.append(agent_type.value)
        return await resolve(db, agent_type)

    monkeypatch.setattr(llm_service, "resolve_model", track_model)
    await run(job_id)
    job = await async_terminal_job(client, job_id)
    assert job["status"] == "failed", job
    assert job["error"]["code"] == "stale_draft"
    assert job["generation_id"] is None
    assert model_calls == []
    timeline = (await client.get(f"/api/timeline/{extension['timeline_id']}")).json()
    assert len(timeline["generations"]) == 2
