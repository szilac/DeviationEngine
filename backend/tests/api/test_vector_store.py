"""Ground truth index endpoints and what capabilities reports about a rebuild. No real embeddings."""

import asyncio

import pytest

from app.services import rag_index
from app.services.vector_store_service import VectorStoreService
from tests.test_rag_index import _write_source, embeddings, google, service, sources  # noqa: F401  (fixtures)


@pytest.fixture
def gate(monkeypatch):
    """Hold every file's indexing until the test opens the gate."""
    event = asyncio.Event()
    original = VectorStoreService.index_ground_truth_file

    async def slow(self, *args, **kwargs):
        await event.wait()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(VectorStoreService, "index_ground_truth_file", slow)
    return event


@pytest.mark.asyncio
async def test_reindex_returns_at_once_and_progress_shows_in_capabilities(
    async_test_client, service, sources, embeddings, google, gate  # noqa: F811
):
    _write_source(sources, "1900-1909")
    _write_source(sources, "1910-1919")

    first = await async_test_client.post("/api/vector-store/ground-truth/reindex")
    await asyncio.sleep(0)
    second = await async_test_client.post("/api/vector-store/ground-truth/reindex")

    assert first.status_code == 202 and first.json()["started"] is True
    assert second.status_code == 202 and second.json()["started"] is False  # reports the running one
    assert embeddings.calls == 0  # still held at the gate: the request did not wait for the work

    rag = (await async_test_client.get("/api/capabilities")).json()["rag"]
    assert rag["state"] == "rebuilding" and rag["usable"] is False
    assert rag["progress"] == {"done": 0, "total": 2, "current": "1900-1909"}

    gate.set()
    await rag_index.wait_for_rebuild()
    rag = (await async_test_client.get("/api/capabilities")).json()["rag"]
    assert rag["state"] == "fresh" and rag["usable"] is True and rag["chunks"] == 4
    assert rag["progress"] is None and rag["last_error"] is None
    assert rag["manifest"]["embedding_model"] == "gemini-embedding-001"
    assert rag["manifest"]["files"] == 2


@pytest.mark.asyncio
async def test_capabilities_reports_stale_lists_and_a_failed_rebuilds_error(
    async_test_client, service, sources, embeddings, google  # noqa: F811
):
    _write_source(sources, "1900-1909")
    await rag_index.run_rebuild(service)
    _write_source(sources, "1910-1919")
    (sources / "1900-1909.md").unlink()

    rag = (await async_test_client.get("/api/capabilities")).json()["rag"]
    assert rag["state"] == "stale" and rag["usable"] is True
    assert (rag["new"], rag["changed"], rag["removed"]) == (["1910-1919"], [], ["1900-1909"])

    embeddings.fail_at = embeddings.calls + 1
    await rag_index.run_rebuild(service)
    rag = (await async_test_client.get("/api/capabilities")).json()["rag"]
    assert "quota exhausted" in rag["last_error"] and rag["state"] == "stale"
    assert rag["usable"] is True  # a stale index still serves smart search


@pytest.mark.asyncio
async def test_reindex_without_a_google_connection_asks_to_connect(
    async_test_client, service, sources, embeddings, monkeypatch  # noqa: F811
):
    from app.services import connections
    from app.services.connections import PROVIDER_ENV

    monkeypatch.setattr(connections, "_saved", {})
    for variable in PROVIDER_ENV["google"].values():
        monkeypatch.delenv(variable, raising=False)

    response = await async_test_client.post("/api/vector-store/ground-truth/reindex")

    assert response.status_code == 409 and response.json()["code"] == "not_connected"
    assert not rag_index.rebuild_in_progress()


@pytest.mark.asyncio
async def test_auto_update_setting_round_trips_and_shows_in_capabilities(async_test_client, service, sources):  # noqa: F811
    assert (await async_test_client.get("/api/capabilities")).json()["rag"]["auto_update"] is False

    response = await async_test_client.put("/api/vector-store/ground-truth/auto-update", json={"enabled": True})
    assert response.status_code == 200 and response.json() == {"enabled": True}
    assert (await async_test_client.get("/api/capabilities")).json()["rag"]["auto_update"] is True

    await async_test_client.put("/api/vector-store/ground-truth/auto-update", json={"enabled": False})
    assert (await async_test_client.get("/api/capabilities")).json()["rag"]["auto_update"] is False


@pytest.mark.asyncio
async def test_startup_starts_one_rebuild_only_when_the_option_is_on(
    db_session, service, sources, embeddings, google, monkeypatch  # noqa: F811
):
    from contextlib import asynccontextmanager
    from unittest.mock import AsyncMock

    from app import main
    from tests.test_rag_index import _connect_google

    async def no_init():
        return None

    @asynccontextmanager
    async def session():
        yield db_session

    monkeypatch.setattr(main, "init_db", no_init)
    monkeypatch.setattr(main.capabilities, "recheck_notebooklm", AsyncMock())
    monkeypatch.setattr(main, "AsyncSessionLocal", session)
    monkeypatch.setattr(main.generation_jobs, "AsyncSessionLocal", session)
    _write_source(sources, "1900-1909")
    await _connect_google(db_session)

    async with main.app.router.lifespan_context(main.app):
        assert not rag_index.rebuild_in_progress() and embeddings.calls == 0  # off by default

    await rag_index.set_auto_update(db_session, True)
    async with main.app.router.lifespan_context(main.app):
        await rag_index.wait_for_rebuild()
        assert rag_index.check_freshness().state == "fresh"
        assert embeddings.calls == 2
