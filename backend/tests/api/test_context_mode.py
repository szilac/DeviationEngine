"""
Context mode (item 12): auto / rag (Smart Search) / full (Full Context).

Behaviour is checked through the public API with every model and retrieval call mocked:
how the configured mode is chosen, what each generation records, and that an explicit
choice never changes silently.
"""

import logging
import os
from unittest.mock import AsyncMock

import pytest
from pydantic_ai.messages import UserPromptPart
from pydantic_ai.models.test import TestModel

from app.services import llm_service
from tests.api.generation_helpers import OUTPUTS, REQUEST as _REQUEST
from tests.api.generation_helpers import result_response, terminal_job

# ---------------------------------------------------------------------------
# The configured mode: saved, then environment, then `full`
# ---------------------------------------------------------------------------


@pytest.fixture
def no_env_mode(monkeypatch):
    monkeypatch.delenv("CONTEXT_RETRIEVAL_MODE", raising=False)


def _configured(client):
    context = client.get("/api/capabilities").json()["context"]
    return context["configured"], context["source"]


def test_nothing_saved_and_no_environment_means_full(test_client, no_env_mode):
    assert _configured(test_client) == ("full", "default")
    assert test_client.get("/api/debug-settings").json()["context_retrieval_mode"] == "full"


@pytest.mark.parametrize("value, mode", [("auto", "auto"), ("rag", "rag"), ("full", "full"), ("legacy", "full"),
                                         (" LEGACY ", "full")])
def test_environment_is_the_fallback_and_legacy_reads_as_full(test_client, monkeypatch, value, mode):
    monkeypatch.setenv("CONTEXT_RETRIEVAL_MODE", value)
    assert _configured(test_client) == (mode, "env")


def test_saved_mode_wins_over_the_environment_and_is_not_written_to_it(test_client, monkeypatch):
    monkeypatch.setenv("CONTEXT_RETRIEVAL_MODE", "full")
    r = test_client.put("/api/debug-settings", json={"context_retrieval_mode": "auto"})
    assert r.status_code == 200 and r.json()["context_retrieval_mode"] == "auto"
    assert os.environ["CONTEXT_RETRIEVAL_MODE"] == "full"          # the environment is left alone
    assert _configured(test_client) == ("auto", "saved")
    assert test_client.get("/api/debug-settings").json()["context_retrieval_mode"] == "auto"


def test_saving_legacy_stores_full(test_client, no_env_mode):
    r = test_client.put("/api/debug-settings", json={"context_retrieval_mode": "legacy"})
    assert r.status_code == 200 and r.json()["context_retrieval_mode"] == "full"
    assert _configured(test_client) == ("full", "saved")


def test_unknown_mode_is_rejected(test_client, no_env_mode):
    r = test_client.put("/api/debug-settings", json={"context_retrieval_mode": "everything"})
    assert r.status_code == 400
    assert _configured(test_client) == ("full", "default")


# ---------------------------------------------------------------------------
# Generations: what is requested, what is used, what never changes silently
# ---------------------------------------------------------------------------


REQUEST = {k: v for k, v in _REQUEST.items() if k != "context_mode"} | {"narrative_mode": "none"}
RAG_TEXT = "RAG HISTORICAL CONTEXT"
PREVIOUS_TEXT = "PREVIOUS GENERATION CONTEXT"


class FakeVectorStore:
    """Stands in for the vector store: no embeddings, no provider; records every retrieval."""

    enabled = True

    def __init__(self):
        self.calls = []
        self.error = None

    async def retrieve_relevant_ground_truth(self, **kwargs):
        self.calls.append("ground_truth")
        if self.error:
            raise self.error
        return RAG_TEXT, {"final_chunks": 3, "total_tokens": 100, "mode": "rag"}

    async def retrieve_previous_generation_context(self, **kwargs):
        self.calls.append("previous")
        if self.error:
            raise self.error
        return PREVIOUS_TEXT, {"final_chunks": 2, "total_tokens": 50, "mode": "rag"}

    async def index_generation_background(self, **kwargs):
        pass


@pytest.fixture
def world(llm_config, job_client, monkeypatch):
    """Mocked models and vector store; Smart Search is available unless a test says otherwise."""
    monkeypatch.delenv("CONTEXT_RETRIEVAL_MODE", raising=False)
    store = FakeVectorStore()
    from app.services import capabilities, vector_store_service
    monkeypatch.setattr(vector_store_service, "get_vector_store_service", lambda: store)
    state = type("World", (), {"store": store, "model_calls": [], "unavailable": None, "contexts": [],
                               "client": job_client})()

    async def unavailable(db):
        return state.unavailable

    monkeypatch.setattr(capabilities, "smart_search_unavailable", unavailable)

    async def model_for(db, agent_type, *args, **kwargs):
        agent = agent_type.value
        model = TestModel(custom_output_args=OUTPUTS[agent])
        request = model.request

        async def record(messages, *args, **kwargs):
            state.model_calls.append(agent)
            if agent == "historian":
                state.contexts.extend(
                    part.content for message in messages for part in message.parts
                    if isinstance(part, UserPromptPart)
                )
            return await request(messages, *args, **kwargs)

        monkeypatch.setattr(model, "request", record)
        return model

    monkeypatch.setattr(llm_service, "resolve_model", model_for)
    monkeypatch.setattr(llm_service, "validate_model_connection", AsyncMock())
    return state


def _create(world, **extra):
    return world.client.post("/api/generate-timeline", json={**REQUEST, **extra})


def _job(world, response):
    assert response.status_code == 202, response.text
    return terminal_job(world.client, response.json()["job_id"])


def _result(world, response):
    return result_response(world.client, _job(world, response)).json()


def _recorded(world, response):
    generation = _result(world, response)["generations"][-1]
    return (generation["context_mode_requested"], generation["context_mode_used"],
            generation["context_fallback_reason"])


def test_default_is_full_context_and_never_touches_the_vector_store(world):
    r = _create(world)
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("full", "full", None)
    assert world.store.calls == []
    assert RAG_TEXT not in world.contexts[0] and world.contexts[0]


def test_explicit_full_ignores_a_configured_smart_search(world):
    world.client.put("/api/debug-settings", json={"context_retrieval_mode": "rag"})
    r = _create(world, context_mode="full")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("full", "full", None)
    assert world.store.calls == []


def test_a_request_without_a_mode_uses_the_saved_default(world):
    world.client.put("/api/debug-settings", json={"context_retrieval_mode": "rag"})
    r = _create(world)
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("rag", "rag", None)
    assert any(RAG_TEXT in context for context in world.contexts)


def test_explicit_smart_search_uses_retrieval(world):
    r = _create(world, context_mode="rag")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("rag", "rag", None)
    assert world.store.calls == ["ground_truth"]


def test_legacy_is_accepted_as_full(world):
    r = _create(world, context_mode="legacy")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("full", "full", None)


def test_unknown_mode_is_a_validation_error(world):
    assert _create(world, context_mode="everything").status_code == 422


def test_explicit_smart_search_that_fails_stops_before_any_model_call(world, caplog):
    world.store.error = RuntimeError("embedding quota exhausted")
    r = _create(world, context_mode="rag")
    job = _job(world, r)
    assert job["status"] == "failed"
    message = job["error"]["message"]
    assert "embedding quota exhausted" in message and "Full Context" in message and "Auto" in message
    assert world.model_calls == []
    assert not world.contexts                      # the report step never ran


def test_explicit_smart_search_when_unavailable_stops_before_any_model_call(world):
    world.unavailable = "The ground truth index is missing."
    r = _create(world, context_mode="rag")
    assert r.status_code == 409
    assert "The ground truth index is missing." in (r.json().get("message") or r.json().get("detail"))
    assert world.model_calls == [] and world.store.calls == []


def test_auto_uses_smart_search_when_it_is_available(world):
    r = _create(world, context_mode="auto")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("auto", "rag", None)


def test_auto_falls_back_when_the_index_is_missing_and_records_why(world, caplog):
    world.unavailable = "The ground truth index is missing."
    caplog.set_level(logging.WARNING)
    r = _create(world, context_mode="auto")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("auto", "full", "The ground truth index is missing.")
    assert world.store.calls == []
    assert any(x.levelno == logging.WARNING and "index is missing" in x.getMessage() for x in caplog.records)


def test_auto_falls_back_when_retrieval_fails_and_records_why(world, caplog):
    world.store.error = RuntimeError("embedding quota exhausted")
    caplog.set_level(logging.WARNING)
    r = _create(world, context_mode="auto")
    assert r.status_code == 202, r.text
    requested, used, reason = _recorded(world, r)
    assert (requested, used) == ("auto", "full") and "embedding quota exhausted" in reason
    assert any(x.levelno == logging.WARNING and "embedding quota exhausted" in x.getMessage()
               for x in caplog.records)
    assert RAG_TEXT not in world.contexts[0]


# ---------------------------------------------------------------------------
# Extensions
# ---------------------------------------------------------------------------


def _timeline(world):
    r = _create(world, context_mode="full")
    assert r.status_code == 202, r.text
    timeline = _result(world, r)
    world.model_calls.clear()
    world.contexts.clear()
    return timeline["id"]


def _extend(world, timeline_id, **extra):
    return world.client.post("/api/extend-timeline", json={
        "timeline_id": timeline_id, "additional_years": 10, "narrative_mode": "none", **extra})


def test_extension_full_does_not_touch_the_vector_store(world):
    r = _extend(world, _timeline(world), context_mode="full")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("full", "full", None)
    assert world.store.calls == []


def test_extension_smart_search_reads_the_previous_generations(world):
    r = _extend(world, _timeline(world), context_mode="rag")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("rag", "rag", None)
    assert world.store.calls == ["previous"] and any(PREVIOUS_TEXT in context for context in world.contexts)


def test_extension_with_failing_smart_search_stops_before_any_model_call(world):
    timeline_id = _timeline(world)
    world.store.error = RuntimeError("embedding quota exhausted")
    r = _extend(world, timeline_id, context_mode="rag")
    job = _job(world, r)
    assert job["status"] == "failed"
    assert "embedding quota exhausted" in job["error"]["message"]
    assert world.model_calls == []
    assert len(world.client.get(f"/api/timeline/{timeline_id}").json()["generations"]) == 1


def test_extension_in_auto_falls_back_and_records_why(world):
    timeline_id = _timeline(world)
    world.unavailable = "Google connection is not set up."
    r = _extend(world, timeline_id, context_mode="auto")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("auto", "full", "Google connection is not set up.")


# ---------------------------------------------------------------------------
# Drafts keep their mode
# ---------------------------------------------------------------------------


def _timeline_count(world):
    timelines = world.client.get("/api/timelines").json()
    return len(timelines if isinstance(timelines, list) else timelines["timelines"])


def _draft(world, **extra):
    r = world.client.post("/api/generate-skeleton", json={**REQUEST, **extra})
    assert r.status_code == 202, r.text
    draft = _result(world, r)
    assert world.client.post(f"/api/skeleton/{draft['id']}/approve").status_code == 200
    world.store.calls.clear()
    world.model_calls.clear()
    return draft


def _from_draft(world, draft, **extra):
    return world.client.post("/api/generate-from-skeleton", json={
        "skeleton_id": draft["id"], "narrative_mode": "none", **extra})


def test_a_draft_stores_its_requested_mode(world):
    assert _draft(world, context_mode="rag")["context_mode"] == "rag"
    assert world.client.get("/api/skeletons").json()[0]["context_mode"] == "rag"


def test_a_draft_without_a_mode_stores_the_configured_one(world):
    world.client.put("/api/debug-settings", json={"context_retrieval_mode": "auto"})
    assert _draft(world)["context_mode"] == "auto"


def test_a_smart_search_draft_produces_its_report_with_smart_search(world):
    draft = _draft(world, context_mode="rag")
    r = _from_draft(world, draft)
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("rag", "rag", None)
    assert world.store.calls == ["ground_truth"]


def test_the_request_can_override_the_draft_mode(world):
    draft = _draft(world, context_mode="rag")
    r = _from_draft(world, draft, context_mode="full")
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("full", "full", None)
    assert world.store.calls == []


def test_a_full_context_draft_never_touches_the_vector_store(world):
    r = _from_draft(world, _draft(world, context_mode="full"))
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("full", "full", None)
    assert world.store.calls == []


def test_draft_report_in_auto_falls_back_and_records_why(world):
    draft = _draft(world, context_mode="auto")
    world.store.error = RuntimeError("embedding quota exhausted")
    r = _from_draft(world, draft)
    assert r.status_code == 202, r.text
    requested, used, reason = _recorded(world, r)
    assert (requested, used) == ("auto", "full") and "embedding quota exhausted" in reason


def test_draft_report_with_failing_smart_search_stops_before_any_model_call(world):
    draft = _draft(world, context_mode="rag")
    world.store.error = RuntimeError("embedding quota exhausted")
    r = _from_draft(world, draft)
    job = _job(world, r)
    assert job["status"] == "failed"
    assert world.model_calls == []
    assert _timeline_count(world) == 0


def test_an_extension_draft_keeps_its_mode_for_the_extension_report(world):
    timeline_id = _timeline(world)
    r = world.client.post("/api/generate-extension-skeleton", json={
        "timeline_id": timeline_id, "additional_years": 10, "narrative_mode": "none", "context_mode": "rag"})
    assert r.status_code == 202, r.text
    draft = _result(world, r)
    assert draft["context_mode"] == "rag"
    assert world.client.post(f"/api/skeleton/{draft['id']}/approve").status_code == 200
    world.store.calls.clear()
    r = world.client.post("/api/extend-from-skeleton", json={
        "timeline_id": timeline_id, "skeleton_id": draft["id"], "narrative_mode": "none"})
    assert r.status_code == 202, r.text
    assert _recorded(world, r) == ("rag", "rag", None)
    assert world.store.calls == ["ground_truth"]


# ---------------------------------------------------------------------------
# Export and import
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_recorded_mode_survives_export_and_import_and_older_files_still_import(
    db_session, timeline_with_generation
):
    import copy
    from sqlalchemy import select
    from app.db_models import GenerationDB
    from app.services import export_service, import_service

    generation = timeline_with_generation.generations[0]
    generation.context_mode_requested, generation.context_mode_used = "auto", "full"
    generation.context_fallback_reason = "The ground truth index is missing."
    await db_session.commit()

    exported = await export_service.export_timeline_to_json(db_session, timeline_with_generation.id)
    new_id = await import_service.import_timeline_from_json(db_session, copy.deepcopy(exported))
    imported = (await db_session.execute(
        select(GenerationDB).where(GenerationDB.timeline_id == str(new_id)))).scalar_one()
    assert (imported.context_mode_requested, imported.context_mode_used, imported.context_fallback_reason) == (
        "auto", "full", "The ground truth index is missing.")

    older = copy.deepcopy(exported)
    for item in older["timeline"]["generations"]:
        for key in ("context_mode_requested", "context_mode_used", "context_fallback_reason"):
            item["metadata"].pop(key, None)
    older_id = await import_service.import_timeline_from_json(db_session, older)
    imported = (await db_session.execute(
        select(GenerationDB).where(GenerationDB.timeline_id == str(older_id)))).scalar_one()
    assert (imported.context_mode_requested, imported.context_mode_used, imported.context_fallback_reason) == (
        None, None, None)


# ---------------------------------------------------------------------------
# Availability, unpatched
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state, usable, embeddings, reason", [
    ("fresh", True, True, None),
    ("stale", True, True, None),
    ("rebuilding", True, True, None),
    ("disabled", False, True, "The vector store is disabled."),
    ("missing", False, True, "The ground truth index is missing."),
    ("incompatible", False, True,
     "The ground truth index was built with different embedding settings and needs a rebuild."),
    ("rebuilding", False, True, "The ground truth index is being rebuilt."),
    ("fresh", True, False, "Google connection is not set up."),
    ("missing", False, False, "Google connection is not set up."),
])
def test_smart_search_unavailable_reasons(state, usable, embeddings, reason):
    from app import models
    from app.services.context_mode import unavailable_reason

    rag = models.RagCapability(state=state, chunks=1, usable=usable)
    availability = models.Availability(
        available=embeddings, reason=None if embeddings else "Google connection is not set up.")
    assert unavailable_reason(rag, availability) == reason


def test_explicit_smart_search_without_a_google_connection_is_refused_with_the_real_check(
        llm_config, test_client, monkeypatch):
    from app.services import connections, llm_service, vector_store_service

    monkeypatch.delenv("CONTEXT_RETRIEVAL_MODE", raising=False)
    monkeypatch.setattr(connections, "_saved", {})
    store = FakeVectorStore()
    monkeypatch.setattr(vector_store_service, "get_vector_store_service", lambda: store)
    calls = []

    async def model_for(*args, **kwargs):
        calls.append(args)
        return TestModel(custom_output_args=OUTPUTS["historian"])

    monkeypatch.setattr(llm_service, "resolve_model", model_for)
    monkeypatch.setattr(llm_service, "validate_model_connection", AsyncMock())
    r = test_client.post("/api/generate-timeline", json={**REQUEST, "context_mode": "rag"})
    assert r.status_code == 409
    assert "Google connection is not set up." in r.json()["message"]
    assert calls == [] and store.calls == []
