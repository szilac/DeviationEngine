"""Provider connection API behavior, including write-only credentials."""


import httpx
import pytest

from app.api.settings import catalog_client
from app.main import app

from app.services import connections


@pytest.fixture(autouse=True)
def isolate_connections(monkeypatch):
    monkeypatch.setattr(connections, "_saved", {})


def test_get_connections_reports_environment_and_saved_sources(test_client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "environment-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "   ")
    monkeypatch.setenv("DEEPL_API_KEY", "deepl-environment-secret")

    response = test_client.get("/api/connections")
    assert response.status_code == 200
    assert set(response.json()) == {"google", "openrouter", "anthropic", "openai", "cliproxy", "deepl"}
    assert response.json()["google"] == {"source": "env", "base_url": None, "updated_at": None}
    assert response.json()["openai"]["source"] == "none"
    assert "environment-secret" not in response.text

    response = test_client.put("/api/connections/google", json={"api_key": " saved-secret "})
    assert response.status_code == 200
    assert response.json()["source"] == "saved"
    assert response.json()["updated_at"] is not None
    assert "saved-secret" not in response.text
    listed = test_client.get("/api/connections")
    assert listed.json()["google"] == response.json()
    assert "saved-secret" not in listed.text

    response = test_client.delete("/api/connections")
    assert response.status_code == 200
    assert {"google", "deepl"} <= set(response.json()["environment_fallbacks"])
    assert "openai" not in response.json()["environment_fallbacks"]
    assert "environment-secret" not in response.text
    assert test_client.get("/api/connections").json()["google"]["source"] == "env"


def test_put_connections_updates_only_requested_fields(test_client, monkeypatch):
    monkeypatch.setenv("CLIPROXY_BASE_URL", "http://environment-proxy.test/v1")
    monkeypatch.setenv("CLIPROXY_API_KEY", "environment-proxy-key")
    monkeypatch.delenv("DEEPL_API_KEY", raising=False)
    test_client.delete("/api/connections")

    response = test_client.put("/api/connections/cliproxy", json={"api_key": "proxy-secret"})
    assert response.status_code == 200
    assert response.json()["source"] == "saved"
    assert response.json()["base_url"] == "http://environment-proxy.test/v1"
    assert "proxy-secret" not in response.text

    response = test_client.put("/api/connections/cliproxy", json={"base_url": " http://saved-proxy.test/v1 "})
    assert response.status_code == 200
    assert response.json()["base_url"] == "http://saved-proxy.test/v1"

    response = test_client.put("/api/connections/cliproxy", json={"base_url": "  "})
    assert response.status_code == 200
    assert response.json()["source"] == "saved"
    assert response.json()["base_url"] == "http://environment-proxy.test/v1"
    assert "cliproxy" in response.json()["environment_fallbacks"]

    assert test_client.put("/api/connections/deepl", json={"api_key": "deepl-secret"}).status_code == 200
    response = test_client.delete("/api/connections/cliproxy")
    assert response.status_code == 200
    assert "cliproxy" in response.json()["environment_fallbacks"]
    assert "proxy-key" not in response.text
    listed = test_client.get("/api/connections")
    assert listed.json()["cliproxy"]["source"] == "env"
    assert listed.json()["deepl"]["source"] == "saved"
    assert "deepl-secret" not in listed.text
    test_client.delete("/api/connections")


def test_put_connections_validation_does_not_echo_keys(test_client):
    response = test_client.put("/api/connections/google", json={"api_key": ["secret-in-invalid-body"]})
    assert response.status_code == 422
    assert "secret-in-invalid-body" not in response.text
    response = test_client.put("/api/connections/unknown", json={"api_key": "unrecognized-provider-secret"})
    assert response.status_code == 404
    assert "unrecognized-provider-secret" not in response.text
    assert test_client.delete("/api/connections/unknown").status_code == 404


def test_put_configuration_rejects_legacy_credentials(test_client):
    requests = [
        ("PUT", "/api/llm-config", {"provider": "google", "model_name": "gemini-2.5-flash",
                                  "api_key_google": "obsolete-secret"}),
        ("POST", "/api/llm/agents/historian", {"agent_type": "historian", "provider": "cliproxy",
                                            "model_name": "gpt-6-luna", "base_url": "obsolete-secret"}),
        ("PUT", "/api/translation/config", {"api_key": "obsolete-secret", "api_tier": "free"}),
    ]
    for method, path, body in requests:
        response = test_client.request(method, path, json=body)
        assert response.status_code == 422
        assert "obsolete-secret" not in response.text


@pytest.mark.asyncio
async def test_post_purge_data_preserves_saved_connections(
    async_test_client, db_session, timeline_db, tmp_path, monkeypatch
):
    from app.services import purge_service, vector_store_service

    monkeypatch.setattr(purge_service, "get_purge_service", lambda: purge_service.PurgeService(tmp_path))
    monkeypatch.setattr(vector_store_service.get_vector_store_service(), "enabled", False)
    saved = await async_test_client.put("/api/connections/google", json={"api_key": "reset-secret"})
    assert saved.status_code == 200

    response = await async_test_client.post("/api/purge-data")
    assert response.status_code == 200
    assert response.json()["stats"]["timelines_deleted"] == 1
    assert "reset-secret" not in response.text

    await connections.load_connections(db_session)
    listed = await async_test_client.get("/api/connections")
    assert listed.json()["google"]["source"] == "saved"
    assert "reset-secret" not in listed.text


def test_get_connections_status_is_local_and_tracks_saved_connection(test_client, monkeypatch):
    async def unexpected_client(*_args, **_kwargs):
        pytest.fail("Status must not use a provider client")

    monkeypatch.setitem(app.dependency_overrides, catalog_client, unexpected_client)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", unexpected_client)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    status = test_client.get("/api/connections/status").json()
    assert status["providers"]["openai"]["state"] == "none"
    assert status["ready"] is False
    test_client.put("/api/connections/openai", json={"api_key": "test-key"})
    status = test_client.get("/api/connections/status").json()
    assert status["providers"]["openai"] == {
        "source": "saved", "state": "saved", "checked_at": None, "error": None,
    }
    assert status["ready"] is False


@pytest.fixture
def provider_http(test_client, monkeypatch):
    for fields in connections.PROVIDER_ENV.values():
        for variable in fields.values():
            monkeypatch.delenv(variable, raising=False)

    def install(handler):
        async def mock_client():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                yield client

        monkeypatch.setitem(app.dependency_overrides, catalog_client, mock_client)

    return install


def test_post_connection_test_checks_openrouter_and_controls_readiness(
    test_client, llm_config, provider_http,
):
    def provider(request):
        assert request.method == "GET"
        assert str(request.url) == "https://openrouter.ai/api/v1/key"
        if request.headers["authorization"] == "Bearer correct-key":
            return httpx.Response(200, json={"data": {}})
        return httpx.Response(401, json={"error": {"message": "Invalid key: wrong-key"}})

    provider_http(provider)
    url = "/api/connections/openrouter"
    status_url = "/api/connections/status"
    test_client.put(url, json={"api_key": "wrong-key"})
    failed = test_client.post(f"{url}/test").json()
    assert failed["ok"] is False
    assert "401" in failed["error"]
    assert "Invalid key" in failed["error"]
    assert "wrong-key" not in failed["error"]
    status = test_client.get(status_url).json()["providers"]["openrouter"]
    assert status == {
        "source": "saved", "state": "failed", "error": failed["error"],
        "checked_at": failed["checked_at"],
    }
    test_client.put(url, json={"api_key": "correct-key"})
    assert test_client.get(status_url).json()["providers"]["openrouter"]["state"] == "saved"
    assert test_client.post(f"{url}/test").json()["ok"] is True
    assert test_client.get(status_url).json()["ready"] is False
    assert test_client.post("/api/models/enabled/openrouter", json={"model_id": "test/model"}).status_code == 200
    assert test_client.put("/api/llm-config", json={
        "provider": "openrouter", "model_name": "test/model",
    }).status_code == 200
    status = test_client.get(status_url).json()
    assert status["global"] == {"provider": "openrouter", "model": "test/model"}
    assert status["providers"]["openrouter"]["state"] == "connected"
    assert status["ready"] is True
    test_client.delete(url)
    assert test_client.get(status_url).json()["ready"] is False


@pytest.mark.parametrize(("key", "host"), [
    ("test-key:fx", "api-free.deepl.com"), ("test-key", "api.deepl.com"),
])
def test_post_connection_test_returns_deepl_environment_quota(test_client, provider_http, monkeypatch, key, host):
    def provider(request):
        assert request.method == "GET"
        assert str(request.url) == f"https://{host}/v2/usage"
        assert request.headers["authorization"] == f"DeepL-Auth-Key {key}"
        return httpx.Response(200, json={"character_limit": 500_000, "character_count": 220})

    provider_http(provider)
    monkeypatch.setenv("DEEPL_API_KEY", key)
    result = test_client.post("/api/connections/deepl/test").json()
    assert result["ok"] is True
    assert result["quota"] == 499_780
    status = test_client.get("/api/connections/status").json()["providers"]["deepl"]
    assert status["source"] == "env"
    assert status["state"] == "connected"
    test_client.delete("/api/connections")
    assert test_client.get("/api/connections/status").json()["providers"]["deepl"]["state"] == "saved"
