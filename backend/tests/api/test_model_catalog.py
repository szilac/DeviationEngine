"""Model settings behavior at the HTTP boundary."""

import httpx
import pytest

from app.api.settings import catalog_client
from app.main import app
from app.services import connections


@pytest.fixture
def mock_catalog(monkeypatch, test_client):
    monkeypatch.setattr(connections, "_saved", {})
    for fields in connections.PROVIDER_ENV.values():
        for variable in fields.values():
            monkeypatch.delenv(variable, raising=False)

    def install(handler):
        async def mock_client():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                yield client

        app.dependency_overrides[catalog_client] = mock_client

    return install


def test_catalog_starts_empty_and_manual_model_can_be_selected(test_client, llm_config):
    enabled_url = "/api/models/enabled"
    assert test_client.get(enabled_url).json()["google"] == []

    selection = {"provider": "google", "model_name": "a-new-model"}
    rejected = test_client.put("/api/llm-config", json=selection)
    assert rejected.status_code == 400
    assert "a-new-model" in rejected.json()["detail"]
    assert "google" in rejected.json()["detail"]

    added = test_client.post(f"{enabled_url}/google", json={"model_id": " a-new-model "})
    assert added.status_code == 200
    assert added.json()["source"] == "manual"
    assert test_client.put("/api/llm-config", json=selection).status_code == 200


def test_refresh_filters_paginates_and_isolates_provider_failures(test_client, mock_catalog, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "google-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-key")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "openrouter-key")
    monkeypatch.setenv("DEEPL_API_KEY", "translation-only-key")
    assert test_client.put("/api/connections/cliproxy", json={
        "base_url": "https://proxy.test/v1/", "api_key": "proxy-key",
    }).status_code == 200
    requested = []

    def handler(request):
        host = request.url.host
        requested.append(host)
        assert request.method == "GET"
        if host == "generativelanguage.googleapis.com":
            assert request.url.path == "/v1beta/models"
            assert request.headers["x-goog-api-key"] == "google-key"
            if request.url.params.get("pageToken") == "more":
                return httpx.Response(200, json={"models": [
                    {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
                ]})
            return httpx.Response(200, json={"nextPageToken": "more", "models": [
                {"name": "models/gemini-3.7-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]},
            ]})
        if host == "api.anthropic.com":
            assert request.url.path == "/v1/models"
            assert request.headers["x-api-key"] == "anthropic-key"
            assert request.headers["anthropic-version"] == "2023-06-01"
            if request.url.params.get("after_id") == "claude-sonnet-5":
                return httpx.Response(200, json={"has_more": False, "data": [{"id": "claude-sonnet-5-5"}]})
            return httpx.Response(200, json={
                "has_more": True, "last_id": "claude-sonnet-5", "data": [{"id": "claude-sonnet-5"}],
            })
        if host == "api.openai.com":
            assert request.url.path == "/v1/models"
            assert request.headers["authorization"] == "Bearer openai-key"
            return httpx.Response(200, json={"data": [{"id": model} for model in (
                "gpt-6-sol", "gpt-6-luna", "text-embedding-3-small", "tts-1", "whisper-1",
                "gpt-transcribe", "dall-e-3", "gpt-image-1", "omni-moderation", "gpt-realtime", "gpt-audio",
            )]})
        if host == "openrouter.ai":
            assert request.url.path == "/api/v1/models"
            assert request.headers["authorization"] == "Bearer openrouter-key"
            return httpx.Response(200, json={"data": [
                {"id": "unranked/text", "architecture": {
                    "input_modalities": ["text", "image"], "output_modalities": ["text"],
                }},
                {"id": "image/output", "architecture": {
                    "input_modalities": ["text"], "output_modalities": ["image"],
                }},
                {"id": "audio/input", "architecture": {
                    "input_modalities": ["audio"], "output_modalities": ["text"],
                }},
            ]})
        assert host == "proxy.test"
        assert request.url.path == "/v1/models"
        assert request.headers["authorization"] == "Bearer proxy-key"
        return httpx.Response(503)

    mock_catalog(handler)
    assert test_client.get("/api/models/enabled").status_code == 200
    assert requested == []
    refresh = test_client.post("/api/models/refresh")
    assert refresh.status_code == 200
    result = refresh.json()
    assert set(result) == {"google", "openai", "anthropic", "openrouter", "cliproxy"}
    assert result["google"]["model_ids"] == ["gemini-3.7-flash", "gemini-3.8-flash"]
    assert result["google"]["preferred_default"] == "gemini-3.8-flash"
    assert result["anthropic"]["model_ids"] == ["claude-sonnet-5", "claude-sonnet-5-5"]
    assert result["anthropic"]["preferred_default"] == "claude-sonnet-5-5"
    assert set(result["openai"]["model_ids"]) == {"gpt-6-sol", "gpt-6-luna"}
    assert result["openai"]["preferred_default"] == "gpt-6-sol"
    assert result["openrouter"]["model_ids"] == ["unranked/text"]
    assert result["openrouter"]["preferred_default"] is None
    assert result["cliproxy"]["error"] == "Model catalogue returned HTTP 503"
    assert all(not models for models in test_client.get("/api/models/enabled").json().values())


def test_retired_models_keep_settings_and_reappear(test_client, mock_catalog, monkeypatch, llm_config):
    monkeypatch.setenv("GEMINI_API_KEY", "google-key")
    listed = ["gemini-3.8-flash", "gemini-3.7-flash"]
    timed_out = False

    def handler(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        if timed_out:
            raise httpx.ReadTimeout("mock timeout", request=request)
        return httpx.Response(200, json={"models": [
            {"name": f"models/{model}", "supportedGenerationMethods": ["generateContent"]}
            for model in listed
        ]})

    mock_catalog(handler)
    refresh = test_client.post("/api/models/refresh").json()
    assert set(refresh) == {"google"}  # The proxy fallback URL alone is not a connection.
    enabled_url = "/api/models/enabled"
    selection = {
        "models": [{"model_id": model, "source": "fetched"} for model in refresh["google"]["model_ids"]],
        "default_model_id": refresh["google"]["preferred_default"],
    }
    saved = test_client.put(f"{enabled_url}/google", json=selection)
    assert saved.status_code == 200
    assert all(model["last_seen_at"] for model in saved.json())

    global_setting = {"provider": "google", "model_name": "gemini-3.7-flash"}
    assert test_client.put("/api/llm-config", json=global_setting).status_code == 200
    for agent in ("historian", "storyteller"):
        request = {"agent_type": agent, **global_setting, "enabled": agent == "historian"}
        assert test_client.post(f"/api/llm/agents/{agent}", json=request).status_code == 201
    assert test_client.post("/api/llm/agents/historian", json={
        "agent_type": "historian", "provider": "openai", "model_name": "gemini-3.7-flash",
    }).status_code == 400
    before = test_client.get("/api/llm/agents").json()
    assert before["agent_configs"]["storyteller"]["enabled"] is False
    assert "storyteller" in before["agents_using_global"]

    listed.remove("gemini-3.7-flash")
    timed_out = True
    failed = test_client.post("/api/models/refresh").json()["google"]
    assert failed["error"] == "Model catalogue request timed out"
    assert all(model["retired_at"] is None for model in failed["enabled_models"])
    timed_out = False

    providers = test_client.post("/api/models/refresh").json()
    retired, replacement = providers["google"]["enabled_models"]
    assert retired["model_id"] == "gemini-3.7-flash"
    assert retired["retired_at"]
    assert retired["used_by"] == ["global", "historian", "storyteller"]
    assert retired["suggested_replacement"] == "gemini-3.8-flash"
    assert replacement["retired_at"] is None
    assert test_client.get(enabled_url).json()["google"] == [retired, replacement]
    assert test_client.get("/api/llm/agents").json() == before

    rejected = test_client.put(f"{enabled_url}/google", json={
        "models": [{"model_id": "gemini-3.8-flash", "source": "fetched"}],
        "default_model_id": "gemini-3.8-flash",
    })
    assert rejected.status_code == 409
    assert "gemini-3.7-flash" in rejected.json()["detail"]
    assert "global, historian, storyteller" in rejected.json()["detail"]

    listed.append("gemini-3.7-flash")
    again = test_client.post("/api/models/refresh").json()["google"]["enabled_models"][0]
    assert again["retired_at"] is None
    assert again["last_seen_at"] != retired["last_seen_at"]


def test_switching_global_provider_uses_saved_default_offline(test_client, llm_config):
    url = "/api/models/enabled/openai"
    first = {"model_id": "custom-a", "source": "manual"}
    second = {"model_id": "custom-b", "source": "manual"}
    assert test_client.put(url, json={
        "models": [first, second], "default_model_id": "custom-b",
    }).status_code == 200
    # Change the default while keeping the old default enabled.
    saved = test_client.put(url, json={"models": [first, second], "default_model_id": "custom-a"})
    assert saved.status_code == 200
    assert [row["model_id"] for row in saved.json() if row["is_default"]] == ["custom-a"]

    response = test_client.put("/api/llm-config", json={"provider": "openai"})
    assert response.status_code == 200
    assert response.json()["model_name"] == "custom-a"

    assert test_client.put("/api/llm-config", json={
        "provider": "openai", "model_name": "custom-b",
    }).status_code == 200
    same_provider = test_client.put("/api/llm-config", json={"provider": "openai"})
    assert same_provider.json()["model_name"] == "custom-b"
    assert test_client.get("/api/llm/agents/historian").json()["using_global"] is True


@pytest.mark.parametrize("model_id", ["", "  ", "x" * 101])
def test_manual_model_ids_are_validated(test_client, model_id):
    response = test_client.post("/api/models/enabled/google", json={"model_id": model_id})
    assert response.status_code == 422


def test_refresh_uses_configured_proxy_without_requiring_a_key(test_client, mock_catalog, monkeypatch):
    monkeypatch.setenv("CLIPROXY_BASE_URL", "http://proxy.test/v1")

    def handler(request):
        assert str(request.url) == "http://proxy.test/v1/models"
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"data": [
            {"id": "proxy-specific-model"}, {"id": "gemini-4-neon-xhigh"},
        ]})

    mock_catalog(handler)
    result = test_client.post("/api/models/refresh").json()
    assert set(result) == {"cliproxy"}
    assert result["cliproxy"]["error"] is None
    assert result["cliproxy"]["preferred_default"] == "gemini-4-neon-xhigh"
    assert result["cliproxy"]["model_ids"] == ["gemini-4-neon-xhigh", "proxy-specific-model"]


def test_put_enabled_models_merge_preserves_other_models(test_client, llm_config):
    url = "/api/models/enabled/openai"
    assert test_client.put(url, json={
        "models": [{"model_id": "existing-model", "source": "manual"}],
        "default_model_id": "existing-model",
    }).status_code == 200
    updated = test_client.put(url, json={
        "models": [{"model_id": "next-model", "source": "fetched"}],
        "default_model_id": "next-model",
        "preserve_existing": True,
    })
    assert updated.status_code == 200
    assert {model["model_id"]: model["is_default"] for model in updated.json()} == {
        "existing-model": True, "next-model": False,
    }
