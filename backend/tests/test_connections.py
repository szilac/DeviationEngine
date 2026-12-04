"""Offline behavior of shared connections and their consumers."""

import ast
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from app.db_models import ProviderConnectionDB, TranslationConfigDB
from app.models import AgentType, ConnectionUpdate
from app.services import audio_service, connections, llm_service, vector_store_service
from app.services.translation_service import get_translation_service


@pytest.fixture(autouse=True)
def isolate_connections(monkeypatch):
    monkeypatch.setattr(connections, "_saved", {})


@pytest.mark.asyncio
async def test_startup_snapshot_prefers_saved_key_and_clearing_reveals_environment(db_session, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", " environment-key ")
    assert connections.resolve_connection("google").api_key == "environment-key"
    assert connections.resolve_connection("google").source == "env"

    db_session.add(ProviderConnectionDB(provider="google", api_key=" saved-key "))
    await db_session.commit()
    await connections.load_connections(db_session)

    assert connections.resolve_connection("google").api_key == "saved-key"
    assert connections.resolve_connection("google").source == "saved"
    await connections.clear_connections(db_session, "google")
    await connections.load_connections(db_session)
    assert connections.resolve_connection("google").api_key == "environment-key"
    monkeypatch.setenv("GEMINI_API_KEY", " \t ")
    assert connections.resolve_connection("google").api_key is None
    assert connections.resolve_connection("google").source == "none"


@pytest.mark.asyncio
async def test_enabled_override_resolves_shared_provider_then_disabled_uses_global(
    db_session, llm_config, agent_llm_config, monkeypatch
):
    agent_llm_config.provider = "openai"
    agent_llm_config.model_name = "agent-model"
    await db_session.commit()
    monkeypatch.setenv("OPENAI_API_KEY", "openai-env-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-env-key")
    await connections.save_connection(db_session, "openai", ConnectionUpdate(api_key="openai-saved-key"))
    await connections.save_connection(db_session, "google", ConnectionUpdate(api_key="gemini-saved-key"))

    model = await llm_service.resolve_model(db_session, AgentType.HISTORIAN)
    assert model.model_name == "agent-model"
    assert model.client.api_key == "openai-saved-key"

    agent_llm_config.enabled = 0
    await db_session.commit()
    model = await llm_service.resolve_model(db_session, AgentType.HISTORIAN)
    assert model.model_name == llm_config.model_name
    assert model.client._api_client.api_key == "gemini-saved-key"
    assert os.environ["OPENAI_API_KEY"] == "openai-env-key"
    assert os.environ["GEMINI_API_KEY"] == "gemini-env-key"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "env_var", "expected_url"),
    [
        ("openrouter", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),
        ("anthropic", "ANTHROPIC_API_KEY", None),
        ("cliproxy", "CLIPROXY_API_KEY", "http://localhost:8317/v1"),
    ],
)
async def test_model_uses_explicit_connection_key(
    db_session, llm_config, monkeypatch, provider, env_var, expected_url
):
    llm_config.provider = provider
    await db_session.commit()
    monkeypatch.setenv(env_var, "env-key")
    monkeypatch.delenv("CLIPROXY_BASE_URL", raising=False)
    await connections.save_connection(db_session, provider, ConnectionUpdate(api_key="saved-key"))

    model = await llm_service.resolve_model(db_session)
    assert model.client.api_key == "saved-key"
    if expected_url:
        assert str(model.client.base_url).rstrip("/") == expected_url
    assert os.environ[env_var] == "env-key"


@pytest.mark.asyncio
async def test_ollama_uses_explicit_endpoint(db_session, llm_config, monkeypatch):
    llm_config.provider = "ollama"
    await db_session.commit()
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://env-ollama.test/v1")
    await connections.save_connection(
        db_session, "ollama", ConnectionUpdate(base_url="http://saved-ollama.test/v1")
    )

    model = await llm_service.resolve_model(db_session)
    assert model.client.api_key == "ollama"
    assert str(model.client.base_url).rstrip("/") == "http://saved-ollama.test/v1"


@pytest.mark.asyncio
async def test_embedding_client_is_reused_and_rebuilt_on_key_change(db_session, monkeypatch):
    monkeypatch.setenv("VECTOR_STORE_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_KEY", "environment-key")
    client = Mock()
    client.return_value.models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=[3.0, 4.0])]
    )
    monkeypatch.setattr(vector_store_service.genai, "Client", client)
    service = vector_store_service.VectorStoreService()

    service._embed_texts(["first"])
    service._embed_texts(["second"])
    await connections.save_connection(db_session, "google", ConnectionUpdate(api_key="saved-key"))
    service._embed_texts(["third"])

    assert client.call_args_list == [call(api_key="environment-key"), call(api_key="saved-key")]


@pytest.mark.asyncio
async def test_tts_uses_key_saved_while_app_is_running(db_session, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "environment-key")
    client = Mock()
    audio_part = SimpleNamespace(inline_data=SimpleNamespace(data=b"\x00\x00"))
    client.return_value.models.generate_content.return_value = SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[audio_part]))]
    )
    monkeypatch.setattr(audio_service.genai, "Client", client)

    await audio_service._generate_tts_audio("Hello.", {"narrator": "Kore"}, 1)
    await connections.save_connection(db_session, "google", ConnectionUpdate(api_key="saved-key"))
    await audio_service._generate_tts_audio("Hello.", {"narrator": "Kore"}, 1)

    assert client.call_args_list == [call(api_key="environment-key"), call(api_key="saved-key")]


@pytest.mark.asyncio
async def test_deepl_uses_shared_connection(db_session, monkeypatch):
    monkeypatch.setenv("DEEPL_API_KEY", "environment-key")
    db_session.add(TranslationConfigDB(id=1, api_tier="pro", enabled=1))
    await db_session.commit()
    await connections.save_connection(db_session, "deepl", ConnectionUpdate(api_key="saved-key"))
    client = Mock()
    monkeypatch.setattr("app.services.translation_service.DeepLClient", client)

    await get_translation_service(db_session)
    await connections.clear_connections(db_session, "deepl")
    await get_translation_service(db_session)

    assert client.call_args_list == [
        call(api_key="saved-key", tier="pro"),
        call(api_key="environment-key", tier="pro"),
    ]


def test_app_does_not_write_credentials_to_environment():
    app = Path(__file__).resolve().parents[1] / "app"
    write_methods = {"os.environ.update", "os.environ.setdefault", "os.putenv", "putenv"}
    violations = []
    for path in app.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
                    and ast.unparse(node.value) in {"os.environ", "environ"}):
                candidates = [node.slice]
            elif isinstance(node, ast.Call) and ast.unparse(node.func) in write_methods | {"environ.update", "environ.setdefault"}:
                candidates = list(ast.walk(node))
            elif (isinstance(node, ast.AugAssign) and ast.unparse(node.target) in {"os.environ", "environ"}):
                candidates = list(ast.walk(node.value))
            else:
                continue
            if any(
                (isinstance(candidate, ast.Constant) and isinstance(candidate.value, str)
                 and candidate.value.endswith(("_API_KEY", "_BASE_URL")))
                or (isinstance(candidate, ast.keyword) and candidate.arg
                    and candidate.arg.endswith(("_API_KEY", "_BASE_URL")))
                for candidate in candidates
            ):
                violations.append(f"{path.relative_to(app)}:{node.lineno}")
    assert violations == []
