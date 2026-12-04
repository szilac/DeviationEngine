"""
The terminal log stays readable: a generation fits on one screen at INFO.

A direct and a reviewed (skeleton) generation run through the real API with every
agent mocked (pydantic-ai TestModel with fixed outputs), and the INFO+ lines they
produce are counted and checked for the milestones a user needs.
"""

import logging

import pytest
from tests.api.generation_helpers import REQUEST, TIMELINE, terminal_job

MAX_INFO_LINES = 25


def _info_lines(caplog):
    # httpx2 is the test client's own request log; uvicorn's access line plays that role for real.
    return [f"{r.levelname} {r.name}: {r.getMessage()}" for r in caplog.records
            if r.levelno >= logging.INFO and r.name != "httpx2"]


def _run_direct(client):
    r = client.post("/api/generate-timeline", json={**REQUEST, "narrative_mode": "advanced_omniscient"})
    assert r.status_code == 202, r.text
    job = terminal_job(client, r.json()["job_id"])
    assert job["status"] == "succeeded", job


def _run_skeleton(client):
    r = client.post("/api/generate-skeleton", json={**REQUEST, "narrative_mode": "none"})
    assert r.status_code == 202, r.text
    job = terminal_job(client, r.json()["job_id"])
    assert job["status"] == "succeeded", job
    skeleton_id = job["skeleton_id"]
    assert client.post(f"/api/skeleton/{skeleton_id}/approve").status_code == 200
    r = client.post("/api/generate-from-skeleton", json={"skeleton_id": skeleton_id, "narrative_mode": "none",
                                                         "context_mode": "full"})
    assert r.status_code == 202, r.text
    job = terminal_job(client, r.json()["job_id"])
    assert job["status"] == "succeeded", job


def _has(lines, *fragments):
    return any(all(f in line for f in fragments) for line in lines)


@pytest.mark.parametrize("flow", [_run_direct, _run_skeleton], ids=["direct", "skeleton"])
def test_generation_fits_on_one_screen(llm_config, job_client, mocked_agents, caplog, flow):
    caplog.set_level(logging.INFO)
    flow(job_client)
    lines = _info_lines(caplog)
    assert len(lines) <= MAX_INFO_LINES, "\n".join(lines)
    assert _has(lines, "Started generate-", " job ")                                               # started
    assert _has(lines, "Generated context")                                                        # context
    assert _has(lines, "LLM model")                                                                # models
    assert _has(lines, "completed successfully in")                                                # step + duration
    assert _has(lines, "Created timeline")                                                         # saved
    assert not [l for l in lines if l.startswith("WARNING")], "\n".join(lines)


def test_reviewed_report_keeps_the_generated_name(llm_config, job_client, mocked_agents):
    _run_skeleton(job_client)
    timelines = job_client.get("/api/timelines").json()
    timelines = timelines if isinstance(timelines, list) else timelines["timelines"]
    assert [t["timeline_name"] for t in timelines] == [TIMELINE["timeline_name"]]


def test_context_fallback_is_a_warning(llm_config, job_client, mocked_agents, caplog, monkeypatch):
    from app.services import capabilities
    from app.services.history_service import get_history_service

    async def available(db):
        return None

    async def failing_rag(*args, **kwargs):
        raise RuntimeError("embedding quota exhausted")

    monkeypatch.setattr(capabilities, "smart_search_unavailable", available)
    monkeypatch.setattr(get_history_service(), "get_context_for_deviation_rag", failing_rag)
    caplog.set_level(logging.INFO)
    r = job_client.post("/api/generate-timeline", json={**REQUEST, "context_mode": "auto", "narrative_mode": "none"})
    assert r.status_code == 202, r.text
    job = terminal_job(job_client, r.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert any(r.levelno == logging.WARNING and "fell back to Full Context" in r.getMessage()
               and "embedding quota exhausted" in r.getMessage() for r in caplog.records)


def test_debug_level_keeps_the_detail(llm_config, job_client, mocked_agents, caplog):
    caplog.set_level(logging.DEBUG)
    _run_direct(job_client)
    messages = [r.getMessage() for r in caplog.records]
    assert any("Executing workflow step" in m for m in messages)
    assert any(m.startswith("Request completed") for m in messages)
