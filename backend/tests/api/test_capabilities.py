"""Capability reporting through the public API without provider calls."""

import socket
from unittest.mock import patch

import httpx
import pytest

from app.config import get_config
from app.services.connections import PROVIDER_ENV


def test_capabilities_reports_degraded_local_state_without_probing(test_client, monkeypatch, tmp_path):
    from app import paths

    for fields in PROVIDER_ENV.values():
        for variable in fields.values():
            monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(paths, "GROUND_TRUTH_DIR", tmp_path)
    monkeypatch.setenv("VECTOR_STORE_PATH", str(tmp_path / "vector"))
    monkeypatch.setenv("VECTOR_STORE_ENABLED", "true")
    monkeypatch.setenv("CONTEXT_RETRIEVAL_MODE", "rag")
    from app.services import capabilities, connections

    def model_import_fails(_module):
        raise ImportError("Model import failed")

    monkeypatch.setattr(connections, "_saved", {})
    monkeypatch.setattr(capabilities, "scan_corpus", capabilities.scan_corpus.__wrapped__)
    monkeypatch.setattr(capabilities, "import_module", model_import_fails)
    monkeypatch.setattr(capabilities, "spacy_status", capabilities.spacy_status.__wrapped__)
    with (
        patch.object(socket.socket, "connect", side_effect=AssertionError("network call")) as connect,
        patch.object(httpx.AsyncClient, "send", side_effect=AssertionError("HTTP call")) as send,
        patch("app.services.notebooklm_service.check_available") as check,
    ):
        response = test_client.get("/api/capabilities")
    connect.assert_not_called()
    send.assert_not_called()
    check.assert_not_called()
    assert response.status_code == 200
    data = response.json()
    assert data["generation"]["global"] == {"provider": None, "model": None}
    assert data["generation"]["ready"] is False
    assert data["embeddings"] == data["tts"] == {
        "available": False, "reason": "Google connection is not set up.",
    }
    assert data["rag"]["state"] == "missing"
    assert (data["rag"]["chunks"], data["rag"]["usable"], data["rag"]["auto_update"]) == (0, False, False)
    assert data["context"] == {
        "configured": "rag", "source": "env", "effective": "unavailable",
        "reason": "Google connection is not set up.",
    }
    assert data["corpus"] == {
        "ok": False, "reports": 0, "first_year": None, "last_year": None,
        "reason": "No readable historical reports were found.",
    }
    assert data["spacy"] == {
        "installed": False, "reason": "Scan Timeline uses a simpler name finder.",
    }
    assert data["date_range"] == {"min": "0001-01-01", "max": "2025-12-31"}
    assert data["translation"]["deepl"]["available"] is False


def test_notebooklm_recheck_updates_the_cached_status(test_client, monkeypatch):
    from app.models import NotebookLMCapability
    from app.services import capabilities

    monkeypatch.setattr(capabilities, "_notebooklm_status", NotebookLMCapability())
    with patch(
        "app.services.notebooklm_service.check_available",
        return_value={"available": True, "authenticated": False},
    ) as check:
        response = test_client.post("/api/capabilities/notebooklm/recheck")
        cached = test_client.get("/api/capabilities").json()["notebooklm"]

    check.assert_awaited_once()
    assert response.status_code == 200
    assert response.json() == cached
    assert cached["installed"] is True
    assert cached["authenticated"] is False
    assert cached["checked_at"] is not None


@pytest.mark.asyncio
async def test_capabilities_reports_index_and_retired_models(async_test_client, db_session, monkeypatch, tmp_path):
    from datetime import datetime, timezone

    import chromadb
    from chromadb.config import Settings

    from app import paths
    from app.db_models import ConnectionCheckDB, EnabledModelDB, LLMConfigDB, TranslationConfigDB
    from app.services import capabilities, connections, rag_index

    monkeypatch.setattr(connections, "_saved", {})
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-google")
    monkeypatch.setenv("DEEPL_API_KEY", "fixture-deepl")
    monkeypatch.setenv("POLLINATIONS_API_KEY", "fixture-images")
    monkeypatch.setenv("VECTOR_STORE_PATH", str(tmp_path / "vector"))
    monkeypatch.setenv("VECTOR_STORE_ENABLED", "true")
    monkeypatch.setenv("CONTEXT_RETRIEVAL_MODE", "rag")
    monkeypatch.setattr(paths, "GROUND_TRUTH_DIR", tmp_path)
    monkeypatch.setattr(capabilities, "scan_corpus", capabilities.scan_corpus.__wrapped__)
    (tmp_path / "1900-1909.md").write_text("Historical report", encoding="utf-8")
    (tmp_path / "1910-1919.md").write_text("Another report", encoding="utf-8")
    (tmp_path / "1920-1929.md").write_bytes(b"\xff")
    (tmp_path / "1930-1939.md").write_text("", encoding="utf-8")

    chromadb.PersistentClient(path=str(tmp_path / "vector"), settings=Settings(anonymized_telemetry=False))
    sources, _ = rag_index._source_hashes(tmp_path)
    rag_index.write_manifest(rag_index.new_manifest({
        "1900-1909": {"md5": sources["1900-1909"], "chunks": 1},
        "1910-1919": {"md5": sources["1910-1919"], "chunks": 1},
        "1930-1939": {"md5": sources["1930-1939"], "chunks": 0},
    }))
    now = datetime.now(timezone.utc)
    db_session.add_all([
        ConnectionCheckDB(provider="google", ok=True, checked_at=now),
        ConnectionCheckDB(provider="deepl", ok=True, checked_at=now),
        LLMConfigDB(id=1, provider="google", model_name="old-model"),
        EnabledModelDB(provider="google", model_id="old-model", source="fetched", retired_at=now),
        TranslationConfigDB(id=1, enabled=False, api_tier="free"),
    ])
    await db_session.commit()

    response = await async_test_client.get("/api/capabilities")
    assert response.status_code == 200
    data = response.json()
    assert data["generation"]["ready"] is True
    assert data["generation"]["retired_models"]["google"][0]["used_by"] == ["global"]
    assert data["context"] == {"configured": "rag", "source": "env", "effective": "rag", "reason": None}
    assert (data["rag"]["state"], data["rag"]["chunks"], data["rag"]["usable"]) == ("fresh", 2, True)
    assert data["corpus"] == {"ok": True, "reports": 2, "first_year": 1900, "last_year": 1919, "reason": None}
    assert data["translation"]["ai"]["available"] is True
    assert data["translation"]["deepl"]["reason"] == "DeepL translation is disabled."
    assert data["images"] == {"available": True, "key": "env"}

    await async_test_client.put("/api/translation/config", json={"enabled": True})
    monkeypatch.setenv("VECTOR_STORE_ENABLED", "false")
    get_config.cache_clear()  # Simulate the restart needed to change this flag.
    disabled = (await async_test_client.get("/api/capabilities")).json()
    assert disabled["translation"]["deepl"]["available"] is True
    assert (disabled["rag"]["state"], disabled["rag"]["chunks"], disabled["rag"]["usable"]) == ("disabled", 0, False)
    assert disabled["context"]["reason"] == "The vector store is disabled."


def test_post_notebooklm_recheck_reports_docker_unavailability_without_probing(test_client, monkeypatch):
    from app.models import NotebookLMCapability
    from app.services import capabilities

    monkeypatch.setenv("DEVIATION_IN_DOCKER", "1")
    monkeypatch.setattr(capabilities, "_notebooklm_status", NotebookLMCapability())
    with patch("app.services.notebooklm_service.check_available") as check:
        response = test_client.post("/api/capabilities/notebooklm/recheck")
        cached = test_client.get("/api/capabilities").json()["notebooklm"]

    check.assert_not_called()
    assert response.status_code == 200
    assert response.json() == cached
    assert cached["installed"] is cached["authenticated"] is False
    assert cached["reason"] == "Not available in Docker: NotebookLM needs a browser login on the host."
