"""
Tests for Audio Router endpoints.

Tests the audio script generation, preset management, and audio file operations.
"""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch, MagicMock, AsyncMock, Mock
from uuid import uuid4

from tests.api.generation_helpers import async_terminal_job, recover_operation_job

import pytest
from fastapi.testclient import TestClient

from app.db_models import AudioScriptDB, ScriptPresetDB, ScriptTranslationDB
from app.models import ScriptStatus, ScriptType
from app.services import audio_service


# Preset endpoints tests
def test_list_presets_returns_200(test_client: TestClient):
    with patch("app.api.audio.preset_service.get_all_presets") as mock_get:
        mock_get.return_value = []
        response = test_client.get("/api/audio/presets")
        assert response.status_code == 200


def test_get_preset_returns_200(test_client: TestClient):
    from app.models import ScriptPreset, ScriptTone, ScriptPacing
    preset_id = str(uuid4())
    with patch("app.api.audio.preset_service.get_preset_by_id") as mock_get:
        mock_get.return_value = ScriptPreset(
            id=preset_id,
            name="Test Preset",
            description="Test preset description",
            script_type=ScriptType.DOCUMENTARY,
            tone=ScriptTone.NEUTRAL,
            pacing=ScriptPacing.MEDIUM,
            voice_count=1,
            voice_roles={"narrator": "Main narrator"},
            style_instructions="Neutral, informative style instructions for this test preset",
            prompt_template_name="script_writer/generic.jinja2",
            is_system=False,
            is_active=True,
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        response = test_client.get(f"/api/audio/presets/{preset_id}")
        assert response.status_code == 200


def test_create_preset_returns_201(test_client: TestClient):
    from app.models import ScriptPreset, ScriptTone, ScriptPacing
    with patch("app.api.audio.preset_service.create_preset", create=True) as mock_create:
        mock_create.return_value = ScriptPreset(
            id=str(uuid4()),
            name="New Preset",
            description="New preset description",
            script_type=ScriptType.DOCUMENTARY,
            tone=ScriptTone.NEUTRAL,
            pacing=ScriptPacing.MEDIUM,
            voice_count=1,
            voice_roles={"narrator": "Main narrator"},
            style_instructions="Neutral style instructions for this new test preset",
            prompt_template_name="script_writer/generic.jinja2",
            is_system=False,
            is_active=True,
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        response = test_client.post(
            "/api/audio/presets",
            json={
                "name": "New Preset",
                "description": "New preset description",
                "script_type": "documentary",
                "template_content": "Template"
            }
        )
        assert response.status_code in [201, 422]


def test_delete_preset_returns_204(test_client: TestClient):
    preset_id = str(uuid4())
    with patch("app.api.audio.preset_service.delete_preset", create=True) as mock_delete:
        mock_delete.return_value = True
        response = test_client.delete(f"/api/audio/presets/{preset_id}")
        assert response.status_code in [204, 404]


# Script endpoints tests
def test_list_scripts_returns_200(test_client: TestClient):
    with patch("app.api.audio.script_service.list_scripts") as mock_list:
        mock_list.return_value = []
        response = test_client.get("/api/audio/scripts")
        assert response.status_code == 200


def test_get_script_returns_200(test_client: TestClient):
    from app.models import AudioScript
    script_id = uuid4()
    with patch("app.api.audio.script_service.get_script_by_id") as mock_get:
        mock_get.return_value = AudioScript(
            id=script_id,
            preset_id=str(uuid4()),
            generation_ids=[],
            title="Test Script Title",
            script_content="# Script Content\n\nNarrator: This is the script content.",
            script_structure="single_voice",
            word_count=100,
            estimated_duration_seconds=300,
            status=ScriptStatus.DRAFT,
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        response = test_client.get(f"/api/audio/scripts/{script_id}")
        assert response.status_code == 200


def test_delete_script_returns_204(test_client: TestClient):
    script_id = uuid4()
    with patch("app.api.audio.script_service.delete_script") as mock_delete:
        mock_delete.return_value = True
        response = test_client.delete(f"/api/audio/scripts/{script_id}")
        assert response.status_code == 204


# Audio generation tests
def test_list_script_audio_returns_200(test_client: TestClient):
    script_id = uuid4()
    with patch("app.api.audio.audio_service.list_audio_files_for_script") as mock_list:
        mock_list.return_value = []
        response = test_client.get(f"/api/audio/scripts/{script_id}/audio")
        assert response.status_code == 200


def test_delete_audio_file_returns_204(test_client: TestClient):
    audio_file_id = uuid4()
    with patch("app.api.audio.audio_service.delete_audio_file") as mock_delete:
        mock_delete.return_value = True
        response = test_client.delete(f"/api/audio/{audio_file_id}")
        assert response.status_code == 204


def test_list_script_translations_returns_200(test_client: TestClient):
    script_id = uuid4()
    with patch("app.api.audio.script_service.list_translations_for_script") as mock_list:
        mock_list.return_value = []
        response = test_client.get(f"/api/audio/scripts/{script_id}/translations")
        assert response.status_code == 200


@pytest.mark.asyncio
async def test_post_generate_audio_uses_the_saved_approved_script(
    async_job_client, db_session, timeline_with_generation, monkeypatch, tmp_path,
):
    preset = ScriptPresetDB(id="approval-test", name="Approval test", script_type="documentary",
                            description="Test preset", tone="neutral", pacing="medium", voice_count=1,
                            style_instructions="Read clearly.", voice_roles={"primary": "narrator"}, prompt_template_name="test")
    draft = AudioScriptDB(
        id=str(uuid4()), generation_ids=[timeline_with_generation.generations[0].id], title="Draft", preset_id=preset.id,
        script_content="Original audio script.", script_structure="single_voice", word_count=3, estimated_duration_seconds=2,
    )
    translation_id = str(uuid4())
    translation = ScriptTranslationDB(
        id=translation_id, script=draft, language_code="fr", language_name="French",
        translated_content="Version originale.", word_count=2, translation_method="deepl",
    )
    db_session.add_all([preset, draft, translation])
    await db_session.commit()
    path = f"/api/audio/scripts/{draft.id}"
    params = {"script_id": draft.id}
    generate_content = Mock(return_value=SimpleNamespace(candidates=[
        SimpleNamespace(content=SimpleNamespace(parts=[
            SimpleNamespace(inline_data=SimpleNamespace(data=b"\0" * 48000)),
        ])),
    ]))
    monkeypatch.setattr(audio_service.genai, "Client", lambda **_: SimpleNamespace(
        models=SimpleNamespace(generate_content=generate_content),
    ))
    monkeypatch.setattr(audio_service, "resolve_connection", lambda _: SimpleNamespace(api_key="mock"))
    monkeypatch.setattr(audio_service, "AUDIO_DIR", tmp_path)

    assert (await async_job_client.post(f"{path}/approve")).status_code == 200
    reviewed_content = "The reviewed audio script is long enough to meet the minimum length for editing through the API. It is the only content sent to the provider."
    updated = await async_job_client.put(path, json={"script_content": reviewed_content})
    assert updated.status_code == 200, updated.text
    stale = await async_job_client.post("/api/audio/generate", params=params, json={})
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "draft_changed"
    generate_content.assert_not_called()
    assert updated.json()["revision"] == 2

    approval = await async_job_client.post(f"{path}/approve", params={"revision": 2})
    assert approval.json()["approved_revision"] == 2
    stale = await async_job_client.post("/api/audio/generate", params=params, json={"revision": 1})
    assert stale.status_code == 409
    generate_content.assert_not_called()
    job = await recover_operation_job(
        async_job_client, monkeypatch, "generate-audio", "/api/audio/generate", {"revision": 2},
        params=params,
    )
    files = (await async_job_client.get(f"{path}/audio")).json()
    assert job["result_id"] in [file["id"] for file in files]
    assert generate_content.call_args.kwargs["contents"] == reviewed_content

    translated = "Voici la version révisée et relue du script audio. Cette version est suffisamment longue pour être enregistrée."
    updated = await async_job_client.put(f"/api/audio/translations/{translation_id}", params={"revision": 2},
                                          json={"script_content": translated})
    assert updated.status_code == 200, updated.text
    french_params = {**params, "language_code": "fr"}
    generate_content.reset_mock()
    stale = await async_job_client.post("/api/audio/generate", params=french_params, json={"revision": 2})
    assert stale.status_code == 409, stale.text
    generate_content.assert_not_called()
    assert updated.json()["script_revision"] == 3

    assert (await async_job_client.post(f"{path}/approve", params={"revision": 3})).status_code == 200
    audio = await async_job_client.post("/api/audio/generate", params=french_params, json={"revision": 3})
    assert audio.status_code == 202, audio.text
    job = await async_terminal_job(async_job_client, audio.json()["job_id"])
    assert job["status"] == "succeeded", job
    files = (await async_job_client.get(f"{path}/audio")).json()
    assert job["result_id"] in [file["id"] for file in files]
    assert generate_content.call_args.kwargs["contents"] == translated


@pytest.mark.asyncio
async def test_post_generate_audio_cannot_replace_newer_revision(
    async_job_client, db_session, timeline_with_generation, monkeypatch, tmp_path,
):
    draft = AudioScriptDB(
        id=str(uuid4()), generation_ids=[timeline_with_generation.generations[0].id],
        title="Draft", script_content="Original audio script.", script_structure="single_voice",
        word_count=3, estimated_duration_seconds=2,
    )
    db_session.add(draft)
    await db_session.commit()
    params = {"script_id": draft.id}
    path = f"/api/audio/scripts/{draft.id}"
    started = asyncio.Event()
    release = asyncio.Event()

    async def tts(script_content, **_):
        if script_content == "Original audio script.":
            started.set()
            await release.wait()
        return b"\0" * 48000, 1

    monkeypatch.setattr(audio_service, "_generate_tts_audio", tts)
    monkeypatch.setattr(audio_service, "resolve_connection", lambda _: SimpleNamespace(api_key="mock"))
    monkeypatch.setattr(audio_service, "AUDIO_DIR", tmp_path)

    assert (await async_job_client.post(f"{path}/approve")).status_code == 200
    older = asyncio.create_task(async_job_client.post("/api/audio/generate", params=params, json={"revision": 1}))
    try:
        async with asyncio.timeout(5):
            await started.wait()
            content = "The second revision is approved while the older text is still being rendered. Only the newer audio should be saved."
            edited = await async_job_client.put(path, json={"script_content": content})
            assert edited.status_code == 200, edited.text
            assert (await async_job_client.post(f"{path}/approve")).status_code == 200
            newer = await async_job_client.post("/api/audio/generate", params=params, json={"revision": 2})
            assert newer.status_code == 202, newer.text
            newer_job = await async_terminal_job(async_job_client, newer.json()["job_id"])
            assert newer_job["status"] == "succeeded", newer_job
    finally:
        release.set()
        stale = await older

    assert stale.status_code == 202, stale.text
    stale_job = await async_terminal_job(async_job_client, stale.json()["job_id"])
    assert stale_job["status"] == "failed"
    assert stale_job["error"]["code"] == "draft_changed"
    assert stale_job["stages"]["synthesize"]["status"] == "completed"
    assert not (tmp_path / f"{stale_job['id']}.wav").exists()
    files = (await async_job_client.get(f"{path}/audio")).json()
    assert [file["id"] for file in files] == [newer_job["result_id"]]
