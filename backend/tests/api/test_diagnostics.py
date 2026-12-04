"""Diagnostics toggles (item 14): saved in app_settings, environment as the fallback, live without a restart."""

import re
from pathlib import Path

import pytest

from app.services import diagnostics
from app.services.vector_store_service import VectorStoreService
from app.utils import prompt_logger

ENV = {"rag_debug_mode": "RAG_DEBUG_MODE", "debug_agent_prompts": "DEBUG_AGENT_PROMPTS"}


@pytest.fixture(autouse=True)
def clean_diagnostics(monkeypatch):
    for name in ENV.values():
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def prompts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(prompt_logger, "AGENT_PROMPTS_DIR", tmp_path)
    return tmp_path


def _log_prompt():
    prompt_logger.save_agent_prompt("historian", "system", "user")


def _restart(db_session):
    """What a server restart does to the in-process state, then the startup load."""
    diagnostics._saved = {}
    return diagnostics.load_diagnostics(db_session)


def test_nothing_saved_and_no_environment_means_off(test_client):
    r = test_client.get("/api/debug-settings").json()
    assert r["rag_debug_mode"] is False and r["debug_agent_prompts"] is False


@pytest.mark.parametrize("field", ENV)
def test_environment_is_the_fallback_when_nothing_is_saved(test_client, monkeypatch, field):
    monkeypatch.setenv(ENV[field], "true")
    assert test_client.get("/api/debug-settings").json()[field] is True


@pytest.mark.parametrize("field", ENV)
def test_a_saved_value_wins_over_the_environment(test_client, monkeypatch, field):
    monkeypatch.setenv(ENV[field], "true")
    r = test_client.put("/api/debug-settings", json={field: False})
    assert r.status_code == 200 and r.json()[field] is False
    assert test_client.get("/api/debug-settings").json()[field] is False


@pytest.mark.parametrize("field", ENV)
def test_saving_never_writes_the_environment(test_client, monkeypatch, field):
    import os
    monkeypatch.setenv(ENV[field], "false")
    assert test_client.put("/api/debug-settings", json={field: True}).json()[field] is True
    assert os.environ[ENV[field]] == "false"


def test_only_the_named_toggle_changes(test_client):
    test_client.put("/api/debug-settings", json={"rag_debug_mode": True})
    r = test_client.put("/api/debug-settings", json={"debug_agent_prompts": True}).json()
    assert r["rag_debug_mode"] is True and r["debug_agent_prompts"] is True


def test_the_vector_store_switch_is_no_longer_settable(test_client, monkeypatch):
    import os
    monkeypatch.setenv("VECTOR_STORE_ENABLED", "true")
    test_client.put("/api/debug-settings", json={"vector_store_enabled": False})
    assert os.environ["VECTOR_STORE_ENABLED"] == "true"
    assert test_client.get("/api/debug-settings").json()["vector_store_enabled"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ENV)
async def test_a_saved_toggle_survives_a_restart(async_test_client, db_session, field):
    r = await async_test_client.put("/api/debug-settings", json={field: True})
    assert r.json()[field] is True

    await _restart(db_session)

    assert (await async_test_client.get("/api/debug-settings")).json()[field] is True


@pytest.mark.asyncio
async def test_saved_off_survives_a_restart_over_an_environment_on(async_test_client, db_session, monkeypatch):
    monkeypatch.setenv("DEBUG_AGENT_PROMPTS", "true")
    await async_test_client.put("/api/debug-settings", json={"debug_agent_prompts": False})

    await _restart(db_session)

    assert (await async_test_client.get("/api/debug-settings")).json()["debug_agent_prompts"] is False
    assert prompt_logger.is_prompt_logging_enabled() is False


def test_a_saved_prompt_logging_toggle_takes_effect_without_a_restart(test_client, prompts_dir):
    _log_prompt()
    assert not list(prompts_dir.iterdir())

    test_client.put("/api/debug-settings", json={"debug_agent_prompts": True})
    assert prompt_logger.is_prompt_logging_enabled() is True
    _log_prompt()
    assert (prompts_dir / "historian_latest.txt").exists()

    (prompts_dir / "historian_latest.txt").unlink()
    test_client.put("/api/debug-settings", json={"debug_agent_prompts": False})
    assert prompt_logger.is_prompt_logging_enabled() is False
    _log_prompt()
    assert not list(prompts_dir.iterdir())


def test_a_saved_rag_debug_toggle_takes_effect_in_a_running_vector_store(test_client):
    store = object.__new__(VectorStoreService)          # no ChromaDB: only the flag is under test
    assert store.debug is False

    test_client.put("/api/debug-settings", json={"rag_debug_mode": True})
    assert store.debug is True

    test_client.put("/api/debug-settings", json={"rag_debug_mode": False})
    assert store.debug is False


def test_the_settings_api_writes_nothing_to_the_environment():
    source = (Path(__file__).resolve().parents[2] / "app" / "api" / "settings.py").read_text(encoding="utf-8")
    assert not re.search(r"os\.environ\b|putenv", source)
