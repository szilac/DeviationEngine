"""Provider connection API behavior, including write-only credentials."""


import pytest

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
    assert set(response.json()) == {"google", "openrouter", "anthropic", "openai", "cliproxy", "deepl", "ollama"}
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
                                            "model_name": "gpt-6-luna", "ollama_base_url": "obsolete-secret"}),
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
