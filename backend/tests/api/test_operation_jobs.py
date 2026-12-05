"""Public submission, result, and recovery contracts for long operations."""

from unittest.mock import AsyncMock

import pytest

from app.agents import ripple_analyst_agent
from app.models import RippleMapOutput
from app.services import llm_service
from tests.api.generation_helpers import async_terminal_job, recover_operation_job
from tests.test_ripple_maps import make_node


@pytest.mark.asyncio
async def test_ripple_job_saves_result_once(
    async_job_client, db_session, timeline_with_generation, sample_generation_data, mocked_agents, monkeypatch,
):
    from app.db_models import GenerationDB

    monkeypatch.setattr(llm_service, "resolve_model", AsyncMock(return_value=None))
    timeline = timeline_with_generation
    generation_id = str(timeline.generations[0].id)
    output = RippleMapOutput(nodes=[make_node("root", source_generation_id=generation_id)], edges=[])
    generate = AsyncMock(return_value=output)
    monkeypatch.setattr(ripple_analyst_agent, "generate_ripple_map", generate)
    url = f"/api/timelines/{timeline.id}/ripple-map"
    body = {"generation_ids": [generation_id]}
    job = await recover_operation_job(async_job_client, monkeypatch, "generate-ripple-map", url, body)
    assert job["timeline_id"] == str(timeline.id)
    saved = (await async_job_client.get(url)).json()
    assert saved["included_generation_ids"] == [generation_id]
    assert saved["nodes"][0]["id"] == "root"
    generate.assert_awaited_once()

    extension = GenerationDB(**{
        **sample_generation_data, "generation_order": 2, "generation_type": "extension",
        "start_year": 10, "end_year": 20,
    })
    db_session.add(extension)
    await db_session.commit()
    addition = RippleMapOutput(nodes=[make_node("extension", source_generation_id=extension.id)], edges=[])
    extend = AsyncMock(return_value=addition)
    monkeypatch.setattr(ripple_analyst_agent, "add_generations_to_ripple_map", extend)
    job = await recover_operation_job(
        async_job_client, monkeypatch, "extend-ripple-map", f"{url}/add-generations",
        {"generation_ids": [extension.id]},
    )
    assert job["result_id"] == saved["id"]
    updated = (await async_job_client.get(url)).json()
    assert updated["included_generation_ids"] == [generation_id, extension.id]
    assert [node["id"] for node in updated["nodes"]] == ["root", "extension"]
    extend.assert_awaited_once()



@pytest.mark.asyncio
async def test_novella_job_saves_story(
    async_job_client, timeline_with_generation, mocked_agents, monkeypatch,
):
    from types import SimpleNamespace
    from app.services import novella_service

    timeline = timeline_with_generation
    output = SimpleNamespace(title="The other road", content="It began at dawn.")
    monkeypatch.setattr(novella_service, "generate_novella_prose", AsyncMock(return_value=output))
    url = f"/api/timelines/{timeline.id}/novellas"
    body = {"generation_ids": [timeline.generations[0].id]}
    job = await recover_operation_job(async_job_client, monkeypatch, "generate-novella", url, body)
    saved = (await async_job_client.get(f"/api/novellas/{job['result_id']}")).json()
    assert saved["title"] == "The other road"
    assert saved["content"] == "It began at dawn."

    output.title = "The road continues"
    continued = await recover_operation_job(
        async_job_client, monkeypatch, "continue-novella", f"/api/novellas/{saved['id']}/continue", body,
    )
    assert continued["subject_id"] == saved["id"]
    series = (await async_job_client.get(f"/api/novellas/{saved['id']}/series")).json()
    assert [story["id"] for story in series] == [saved["id"], continued["result_id"]]
    assert series[1]["title"] == "The road continues"
    assert [story["series_order"] for story in series] == [1, 2]



@pytest.mark.asyncio
async def test_script_job_saves_draft(
    async_job_client, db_session, timeline_with_generation, mocked_agents, monkeypatch,
):
    from types import SimpleNamespace
    from app.db_models import ScriptPresetDB
    from app.services import script_service

    timeline = timeline_with_generation
    preset = ScriptPresetDB(
        id="job-preset", name="Job preset", script_type="documentary", description="Test preset",
        tone="neutral", pacing="medium", voice_count=1, style_instructions="Read clearly.",
        voice_roles={"primary": "narrator"}, prompt_template_name="test",
    )
    db_session.add(preset)
    await db_session.commit()
    output = SimpleNamespace(
        suggested_title="An audio script", script_content="Our recording begins here.",
        word_count=4, estimated_duration_seconds=2,
    )
    monkeypatch.setattr(script_service, "generate_script", AsyncMock(return_value=output))
    monkeypatch.setattr(llm_service, "resolve_model", AsyncMock(return_value=SimpleNamespace(name=lambda: "mock")))
    job = await recover_operation_job(
        async_job_client, monkeypatch, "generate-audio-script", "/api/audio/scripts/generate",
        {"generation_ids": [timeline.generations[0].id], "preset_id": preset.id},
    )
    assert job["timeline_id"] == str(timeline.id)
    saved = (await async_job_client.get(f"/api/audio/scripts/{job['result_id']}")).json()
    assert saved["status"] == "draft"
    assert saved["script_content"] == output.script_content


@pytest.mark.asyncio
async def test_profile_job_saves_the_character_profile(
    async_job_client, timeline_with_generation, mocked_agents, monkeypatch,
):
    from types import SimpleNamespace
    from app.agents import character_profiler_agent

    timeline = timeline_with_generation
    created = await async_job_client.post(f"/api/timelines/{timeline.id}/characters/custom", json={
        "name": "Ada North", "user_provided_bio": "A chronicle archivist.",
    })
    assert created.status_code == 201, created.text
    character_id = created.json()["id"]
    output = SimpleNamespace(
        full_name="Ada North", title="Archivist", birth_year=1880, death_year=None,
        short_bio="Keeper of the archives", role_summary="Archivist", importance_score=0.7,
        chunks=[SimpleNamespace(chunk_type="biography", content="Her story", year_start=1880,
                                year_end=1924, related_figures=[])],
    )
    monkeypatch.setattr(character_profiler_agent, "generate_character_profile", AsyncMock(return_value=output))
    monkeypatch.setattr(llm_service, "resolve_model", AsyncMock(return_value=SimpleNamespace(name="mock")))
    job = await recover_operation_job(
        async_job_client, monkeypatch, "generate-character-profile",
        f"/api/characters/{character_id}/generate-profile", {"cutoff_year": 1924},
    )
    assert job["timeline_id"] == str(timeline.id)
    profile = (await async_job_client.get(f"/api/characters/{character_id}/profiles/{job['result_id']}")).json()
    assert profile["short_bio"] == output.short_bio
    assert profile["chunks"][0]["content"] == "Her story"


@pytest.mark.asyncio
async def test_jobs_list_combines_notebooklm_status_and_timeline(
    async_job_client, db_session, timeline_with_generation, mocked_agents, monkeypatch,
):
    from app.db_models import NotebookLMJobDB

    timeline = timeline_with_generation
    generation_id = timeline.generations[0].id
    db_session.add(NotebookLMJobDB(
        generation_ids=[generation_id], nlm_format="deep_dive",
        nlm_length="default", language_code="en", status="polling",
    ))
    await db_session.commit()
    monkeypatch.setattr(llm_service, "resolve_model", AsyncMock(return_value=None))
    monkeypatch.setattr(ripple_analyst_agent, "generate_ripple_map", AsyncMock(
        return_value=RippleMapOutput(nodes=[], edges=[]),
    ))
    submission = await async_job_client.post(f"/api/timelines/{timeline.id}/ripple-map", json={
        "generation_ids": [generation_id],
    })
    await async_terminal_job(async_job_client, submission.json()["job_id"])

    jobs = (await async_job_client.get("/api/jobs", params={"include_notebooklm": True})).json()
    assert {job["kind"] for job in jobs} == {"generate-ripple-map", "notebooklm"}
    assert {job["timeline_id"] for job in jobs} == {str(timeline.id)}
    assert {job["timeline_name"] for job in jobs} == {timeline.root_deviation_description}
    [running] = (await async_job_client.get("/api/jobs", params={
        "include_notebooklm": True, "status": "running",
    })).json()
    assert running["kind"] == "notebooklm"
    assert running["notebooklm_phase"] == "polling"
    assert (await async_job_client.post(f"/api/jobs/{running['id']}/retry")).status_code == 404
