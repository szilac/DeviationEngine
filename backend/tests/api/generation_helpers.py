"""Helpers for following generation job results in API tests."""

import asyncio
import json
from time import monotonic, sleep


SECTIONS = ["executive_summary", "political_changes", "conflicts_and_wars", "economic_impacts",
            "social_developments", "technological_shifts", "key_figures", "long_term_implications"]
TIMELINE = {"timeline_name": "The Left Turn", **{s: f"{s} text." for s in SECTIONS}, "narrative_prose": None}
OUTPUTS = {
    "historian": TIMELINE,
    "skeleton_historian": TIMELINE,
    "storyteller": {"narrative_prose": "The car turned left on Appel Quay."},
    "skeleton": {
        "summary": "Europe avoids war.",
        "events": [  # 1914-1933: the report then covers 20 years, matching the world-state year (1934)
            {"event_date": f"{1914 + round(i * 19 / 14)}-06-28", "location": "Vienna",
             "description": f"Event {i} unfolds in Vienna."}
            for i in range(15)
        ],
    },
    "world_state_extractor": {
        "as_of_year": 1934, "summary": "Europe at peace.",
        "entities": [{"name": "Austria-Hungary", "type": "nation", "status": "federal monarchy"}],
        "relations": [],
    },
}
REQUEST = {
    "deviation_date": "1914-06-28",
    "deviation_description": "Archduke Franz Ferdinand's driver takes the correct turn in Sarajevo.",
    "simulation_years": 20,
    "scenario_type": "local_deviation",
    "context_mode": "full",
}


FINAL_STATUSES = {"succeeded", "failed", "interrupted"}


def terminal_job(client, job_id):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] in FINAL_STATUSES:
            return job
        sleep(0.01)
    raise AssertionError(f"Job {job_id} did not finish: {job}")


async def async_terminal_job(client, job_id):
    async with asyncio.timeout(5):
        while True:
            response = await client.get(f"/api/jobs/{job_id}")
            assert response.status_code == 200, response.text
            job = response.json()
            if job["status"] in FINAL_STATUSES:
                return job
            await asyncio.sleep(0.01)


def result_response(client, job):
    assert job["status"] == "succeeded", job
    if job["generation_id"]:
        response = client.get(f"/api/timeline/{job['timeline_id']}")
    else:
        response = client.get(f"/api/skeleton/{job['skeleton_id']}")
    assert response.status_code == 200, response.text
    return response


def event_payloads(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line[len("data: "):]) for line in response.text.splitlines()
            if line.startswith("data: ")]


async def recover_operation_job(client, monkeypatch, kind, url, body, *, params=None):
    """Interrupt and fail an operation before running its real worker with mocked providers."""
    from dataclasses import replace
    from app.services import generation_jobs

    original = generation_jobs.PLANS[kind]
    entered = asyncio.Event()
    calls = 0

    async def execute(*args):
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            await asyncio.Event().wait()
        elif calls == 2:
            raise RuntimeError("Injected generation failure")
        return await original.execute(*args)

    monkeypatch.setitem(generation_jobs.PLANS, kind, replace(original, execute=execute))
    headers = {"Idempotency-Key": f"recovery:{kind}"}
    response = await client.post(url, params=params, json=body, headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    async with asyncio.timeout(5):
        await entered.wait()
    duplicate = await client.post(url, params=params, json=body, headers=headers)
    assert duplicate.status_code == 202, duplicate.text
    assert duplicate.json() == response.json()

    await generation_jobs.stop_jobs()
    await generation_jobs.interrupt_jobs()
    interrupted = await async_terminal_job(client, job_id)
    assert interrupted["status"] == "interrupted", interrupted

    retry = await client.post(f"/api/jobs/{job_id}/retry")
    assert retry.status_code == 202, retry.text
    failed = await async_terminal_job(client, job_id)
    assert failed["status"] == "failed", failed
    assert failed["error"]["message"] == "Injected generation failure"
    assert failed["stages"][original.stage]["status"] == "failed"

    retry = await client.post(f"/api/jobs/{job_id}/retry")
    assert retry.status_code == 202, retry.text
    job = await async_terminal_job(client, job_id)
    assert job["status"] == "succeeded", job
    assert job["attempt_count"] == calls == 3
    assert event_payloads(await client.get(f"/api/jobs/{job_id}/events"))[-1]["job"] == job
    return job
