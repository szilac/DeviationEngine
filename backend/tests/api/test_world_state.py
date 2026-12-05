from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db_models import GenerationDB
from app.services import llm_service
from tests.api.generation_helpers import async_terminal_job
from tests.test_world_state import state
from tests.test_world_state_workflows import fake_history, fake_agents  # noqa: F401


@pytest.fixture
def no_external_services(monkeypatch):
    from app.services import generation_jobs, history_service, vector_store_service
    history = SimpleNamespace(
        get_available_periods=lambda: [{'start': 1900, 'end': 1950}],
        get_context_for_deviation=AsyncMock(return_value='History'),
        get_context_for_extension_rag=AsyncMock(return_value=('History', {})),
        get_context_for_skeleton_rag=AsyncMock(return_value=('History', {})),
    )
    monkeypatch.setattr(history_service, 'get_history_service', lambda: history)
    monkeypatch.setattr(generation_jobs, 'get_history_service', lambda: history)
    monkeypatch.setattr(llm_service, 'validate_model_connection', AsyncMock())
    monkeypatch.setattr(vector_store_service, 'get_vector_store_service', lambda: SimpleNamespace(enabled=False))


@pytest.mark.asyncio
@pytest.mark.parametrize('path', ['direct', 'direct_extension', 'skeleton', 'skeleton_extension'])
@pytest.mark.parametrize('populated', [True, False])
async def test_http_snapshot_paths(
    async_job_client, db_session, timeline_with_generation, skeleton_with_events,
    monkeypatch, fake_agents, no_external_services, path, populated,
):
    from app.agents import world_state_extractor_agent as extractor

    extension = 'extension' in path
    latest_event = max(skeleton_with_events.events, key=lambda event: event.event_year)
    latest_event.event_date = '1923-06-28'
    latest_event.event_year = 9
    if path == 'skeleton_extension':
        skeleton_with_events.skeleton_type = 'extension_draft'
        skeleton_with_events.parent_timeline_id = timeline_with_generation.id
        skeleton_with_events.extension_start_year = 10
        skeleton_with_events.expected_parent_generation_id = timeline_with_generation.generations[0].id
        skeleton_with_events.extension_end_year = 20
    await db_session.commit()
    snapshot = state(1934 if extension else 1924)
    extract = (
        AsyncMock(return_value=snapshot) if populated
        else AsyncMock(side_effect=RuntimeError('extraction failed'))
    )
    monkeypatch.setattr(extractor, 'extract_world_state', extract)
    endpoints = {
        'direct': ('/api/generate-timeline', dict(
            deviation_date='1914-06-28', deviation_description='A different history unfolds',
            simulation_years=10, scenario_type='local_deviation')),
        'direct_extension': ('/api/extend-timeline', dict(
            timeline_id=timeline_with_generation.id, additional_years=10)),
        'skeleton': ('/api/generate-from-skeleton', dict(skeleton_id=skeleton_with_events.id)),
        'skeleton_extension': ('/api/extend-from-skeleton', dict(
            timeline_id=timeline_with_generation.id, skeleton_id=skeleton_with_events.id)),
    }
    url, body = endpoints[path]
    if "skeleton_id" in body:
        approval = await async_job_client.post(f"/api/skeleton/{body['skeleton_id']}/approve")
        assert approval.status_code == 200, approval.text
        body["revision"] = approval.json()["revision"]
    response = await async_job_client.post(url, json={**body, 'narrative_mode': 'none', 'context_mode': 'full'})
    assert response.status_code == 202, response.text
    job = await async_terminal_job(async_job_client, response.json()['job_id'])
    assert job['status'] == 'succeeded', job
    assert job['stages']['world_state']['status'] == ('completed' if populated else 'failed')
    result = await async_job_client.get(f"/api/timeline/{job['timeline_id']}")
    latest = result.json()['generations'][-1]
    expected = snapshot.model_dump(mode='json') if populated else None
    assert latest['world_state_snapshot'] == expected
    assert latest['key_figures'] == 'Report key_figures'
    assert extract.await_args.args[3] == snapshot.as_of_year


@pytest.mark.asyncio
@pytest.mark.parametrize('path', ['direct', 'skeleton'])
@pytest.mark.parametrize('failure', ['error', 'timeout'])
async def test_real_extension_failure_still_saves(async_job_client, db_session, async_engine, timeline_with_generation, skeleton_with_events, monkeypatch, fake_agents, no_external_services, path, failure):
    import asyncio
    from app.agents import world_state_extractor_agent as extractor
    async def failing(*args, **kwargs):
        if failure == 'timeout':
            await asyncio.Event().wait()
        raise RuntimeError('Extraction failed')
    monkeypatch.setattr(extractor, 'extract_world_state', failing)
    monkeypatch.setattr(extractor, 'EXTRACTION_TIMEOUT_SECONDS', .01)
    skeleton_with_events.skeleton_type = 'extension_draft'
    skeleton_with_events.parent_timeline_id = timeline_with_generation.id
    skeleton_with_events.extension_start_year = 10
    skeleton_with_events.extension_end_year = 20
    skeleton_with_events.expected_parent_generation_id = timeline_with_generation.generations[0].id
    await db_session.commit()
    body = dict(timeline_id=timeline_with_generation.id, narrative_mode='none', context_mode='full')
    if path == 'direct':
        url = '/api/extend-timeline'
        body['additional_years'] = 10
    else:
        url = '/api/extend-from-skeleton'
        body['skeleton_id'] = skeleton_with_events.id
        approval = await async_job_client.post(f"/api/skeleton/{skeleton_with_events.id}/approve")
        assert approval.status_code == 200, approval.text
        body["revision"] = approval.json()["revision"]
    response = await async_job_client.post(url, json=body)
    assert response.status_code == 202, response.text
    job = await async_terminal_job(async_job_client, response.json()['job_id'])
    assert job['status'] == 'succeeded', job
    assert job['stages']['world_state']['status'] == 'failed'
    result = await async_job_client.get(f"/api/timeline/{job['timeline_id']}")
    latest = result.json()['generations'][-1]
    assert latest['generation_order'] == 2
    assert latest['world_state_snapshot'] is None
    assert latest['key_figures'] == 'Report key_figures'
    await db_session.commit()
    async with AsyncSession(async_engine) as fresh:
        saved = await fresh.get(GenerationDB, latest['id'])
        assert saved.world_state_snapshot is None
        assert saved.key_figures == 'Report key_figures'


@pytest.mark.asyncio
async def test_http_export_import(async_test_client, db_session, timeline_with_generation):
    import json
    expected = state(1924).model_dump(mode='json')
    timeline_with_generation.generations[0].world_state_snapshot = expected
    await db_session.commit()
    response = await async_test_client.get(f'/api/timeline/{timeline_with_generation.id}/export')
    assert response.status_code == 200
    data = response.json()
    imported = await async_test_client.post('/api/timeline/import', files={'file': ('state.devtl', json.dumps(data), 'application/json')})
    assert imported.status_code == 201, imported.text
    assert imported.json()['generations'][0]['world_state_snapshot'] == expected
    data['timeline']['generations'][0]['world_state_snapshot'] = dict(expected, as_of_year=999)
    invalid = await async_test_client.post('/api/timeline/import', files={'file': ('bad.devtl', json.dumps(data), 'application/json')})
    assert invalid.status_code == 422, invalid.text
