"""
Draft settings (item 15): a draft stores the narrative mode, custom POV, context mode and, for an
extension, the parent generation it was drafted against. Its report uses them unless the request
overrides them, so a draft opened later (another tab, another day) behaves as it was set up.

Every model call is mocked.
"""

import json
import sqlite3

import pytest

from tests.api.generation_helpers import REQUEST as _REQUEST
from tests.api.generation_helpers import result_response, terminal_job

POV = "A Viennese tram conductor in 1920"
REQUEST = {**_REQUEST, "context_mode": "full"}


@pytest.fixture
def world(llm_config, job_client, mocked_agents, async_engine):
    return type("World", (), {"client": job_client, "db_path": async_engine.url.database})()


def _finish(world, response):
    assert response.status_code == 202, response.text
    return terminal_job(world.client, response.json()["job_id"])


def _job_request(world, job_id):
    with sqlite3.connect(world.db_path) as conn:
        (request,) = conn.execute("SELECT request FROM generation_jobs WHERE id = ?", (job_id,)).fetchone()
    return json.loads(request)


def _draft(world, **extra):
    job = _finish(world, world.client.post("/api/generate-skeleton", json={**REQUEST, **extra}))
    draft = result_response(world.client, job).json()
    assert world.client.post(f"/api/skeleton/{draft['id']}/approve").status_code == 200
    return draft


def _timeline(world):
    job = _finish(world, world.client.post("/api/generate-timeline", json={**REQUEST, "narrative_mode": "none"}))
    return result_response(world.client, job).json()


def _extension_draft(world, timeline_id, **extra):
    body = {"timeline_id": timeline_id, "additional_years": 10, "context_mode": "full", **extra}
    job = _finish(world, world.client.post("/api/generate-extension-skeleton", json=body))
    draft = result_response(world.client, job).json()
    assert world.client.post(f"/api/skeleton/{draft['id']}/approve").status_code == 200
    return draft


def _latest_generation(world, job):
    return result_response(world.client, job).json()["generations"][-1]


def test_a_timeline_draft_stores_and_returns_its_settings(world):
    draft = _draft(world, narrative_mode="advanced_custom_pov", narrative_custom_pov=POV, context_mode="auto")
    assert (draft["narrative_mode"], draft["narrative_custom_pov"], draft["context_mode"]) == (
        "advanced_custom_pov", POV, "auto")
    assert draft["expected_parent_generation_id"] is None
    stored = world.client.get(f"/api/skeleton/{draft['id']}").json()
    assert (stored["narrative_mode"], stored["narrative_custom_pov"]) == ("advanced_custom_pov", POV)
    listed = world.client.get("/api/skeletons").json()[0]
    assert listed["narrative_mode"] == "advanced_custom_pov"


def test_an_extension_draft_stores_its_settings_and_the_parent_generation_it_saw(world):
    timeline = _timeline(world)
    parent = timeline["generations"][-1]["id"]
    draft = _extension_draft(world, timeline["id"], narrative_mode="advanced_omniscient")
    assert draft["narrative_mode"] == "advanced_omniscient"
    assert draft["narrative_custom_pov"] is None
    assert draft["expected_parent_generation_id"] == parent


def test_a_timeline_draft_report_uses_the_stored_narrative_settings(world):
    draft = _draft(world, narrative_mode="advanced_custom_pov", narrative_custom_pov=POV)
    response = world.client.post("/api/generate-from-skeleton", json={"skeleton_id": draft["id"]})
    job = _finish(world, response)
    assert job["status"] == "succeeded", job
    generation = _latest_generation(world, job)
    assert (generation["narrative_mode"], generation["narrative_custom_pov"]) == ("advanced_custom_pov", POV)
    inputs = _job_request(world, response.json()["job_id"])["inputs"]
    assert (inputs["narrative_mode"], inputs["narrative_custom_pov"]) == ("advanced_custom_pov", POV)


def test_an_extension_draft_report_uses_the_stored_settings(world):
    timeline = _timeline(world)
    draft = _extension_draft(
        world, timeline["id"], narrative_mode="advanced_custom_pov", narrative_custom_pov=POV, context_mode="full")
    response = world.client.post(
        "/api/extend-from-skeleton", json={"timeline_id": timeline["id"], "skeleton_id": draft["id"]})
    job = _finish(world, response)
    assert job["status"] == "succeeded", job
    generation = _latest_generation(world, job)
    assert (generation["narrative_mode"], generation["narrative_custom_pov"]) == ("advanced_custom_pov", POV)
    assert generation["context_mode_requested"] == "full"
    request = _job_request(world, response.json()["job_id"])
    assert request["inputs"]["narrative_custom_pov"] == POV
    assert request["expected_parent_generation_id"] == timeline["generations"][-1]["id"]


def test_the_request_can_override_the_stored_narrative_settings(world):
    draft = _draft(world, narrative_mode="advanced_custom_pov", narrative_custom_pov=POV)
    response = world.client.post(
        "/api/generate-from-skeleton", json={"skeleton_id": draft["id"], "narrative_mode": "basic"})
    job = _finish(world, response)
    assert job["status"] == "succeeded", job
    generation = _latest_generation(world, job)
    assert generation["narrative_mode"] == "basic"
    assert generation["narrative_custom_pov"] is None


def test_a_draft_made_without_narrative_settings_reports_in_basic_mode(world):
    draft = _draft(world)
    assert draft["narrative_mode"] == "basic"
    job = _finish(world, world.client.post("/api/generate-from-skeleton", json={"skeleton_id": draft["id"]}))
    assert _latest_generation(world, job)["narrative_mode"] == "basic"


def test_repeating_a_draft_report_with_the_same_key_returns_the_same_job(world):
    draft = _draft(world, narrative_mode="advanced_custom_pov", narrative_custom_pov=POV)
    headers = {"Idempotency-Key": "draft-report-1"}
    first = world.client.post("/api/generate-from-skeleton", json={"skeleton_id": draft["id"]}, headers=headers)
    second = world.client.post("/api/generate-from-skeleton", json={"skeleton_id": draft["id"]}, headers=headers)
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    terminal_job(world.client, first.json()["job_id"])
