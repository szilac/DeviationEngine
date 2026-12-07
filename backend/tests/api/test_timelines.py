"""
Tests for Timeline API endpoints.

This module tests:
- Timeline generation from deviation parameters
- Timeline listing and retrieval
- Timeline deletion
- Generation deletion
- Timeline extension workflow
"""

from uuid import UUID, uuid4
from unittest.mock import patch, MagicMock
import httpx
import pytest
from starlette.testclient import TestClient

from tests.api.generation_helpers import REQUEST, result_response, terminal_job


# ============================================================================
# Timeline Generation Tests
# ============================================================================


def test_generate_timeline_invalid_date_400(test_client: TestClient):
    """Test that generate timeline rejects invalid dates."""
    response = test_client.post(
        "/api/generate-timeline",
        json={
            "deviation_date": "2050-01-01",  # Future date
            "deviation_description": "Test deviation with minimum 20 characters",
            "simulation_years": 10,
            "scenario_type": "local_deviation",
            "narrative_mode": "none"
        }
    )

    assert response.status_code in [400, 422]


# ============================================================================
# List and Get Timeline Tests
# ============================================================================


def test_list_timelines_returns_200(test_client: TestClient):
    """Test that list timelines returns 200 OK."""
    with patch("app.api.timelines.timeline_service.get_all_timelines") as mock_list:
        mock_list.return_value = []

        response = test_client.get("/api/timelines")

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)


def test_get_timeline_returns_200(test_client: TestClient):
    """Test that get timeline by ID returns 200 OK."""
    timeline_id = uuid4()

    with patch("app.api.timelines.timeline_service.get_timeline_by_id") as mock_get:
        mock_timeline = MagicMock()
        mock_timeline.id = timeline_id
        mock_timeline.parent_timeline_id = None
        mock_timeline.branch_point_year = None
        mock_timeline.branch_deviation_description = None
        mock_timeline.timeline_name = None
        mock_timeline.root_deviation_date = "1914-06-28"
        mock_timeline.root_deviation_description = "Test"
        mock_timeline.scenario_type = "local_deviation"
        mock_timeline.generations = []
        mock_timeline.created_at = "2024-01-01T00:00:00"
        mock_get.return_value = mock_timeline

        response = test_client.get(f"/api/timeline/{timeline_id}")

        assert response.status_code == 200


def test_get_timeline_not_found_404(test_client: TestClient):
    """Test that get timeline returns 404 for nonexistent timeline."""
    timeline_id = uuid4()

    with patch("app.api.timelines.timeline_service.get_timeline_by_id") as mock_get:
        mock_get.return_value = None

        response = test_client.get(f"/api/timeline/{timeline_id}")

        assert response.status_code == 404


# ============================================================================
# Delete Timeline Tests
# ============================================================================


def test_delete_timeline_returns_204(test_client: TestClient):
    """Test that delete timeline returns 204 No Content."""
    timeline_id = uuid4()

    with patch("app.api.timelines.timeline_service.delete_timeline") as mock_delete:
        mock_delete.return_value = True

        response = test_client.delete(f"/api/timeline/{timeline_id}")

        assert response.status_code == 204


def test_delete_timeline_not_found_404(test_client: TestClient):
    """Test that delete returns 404 for nonexistent timeline."""
    timeline_id = uuid4()

    with patch("app.api.timelines.timeline_service.delete_timeline") as mock_delete:
        mock_delete.return_value = False

        response = test_client.delete(f"/api/timeline/{timeline_id}")

        assert response.status_code == 404


# ============================================================================
# Delete Generation Tests
# ============================================================================


def test_delete_generation_returns_204(test_client: TestClient):
    """Test that delete generation returns 204 No Content."""
    timeline_id = uuid4()
    generation_id = uuid4()

    with patch("app.api.timelines.timeline_service.get_timeline_by_id") as mock_get_timeline, \
         patch("app.api.timelines.timeline_service.delete_generation") as mock_delete:

        mock_timeline = MagicMock()
        mock_timeline.id = timeline_id
        mock_timeline.generations = [
            MagicMock(id=generation_id),
            MagicMock(id=uuid4())
        ]
        mock_get_timeline.return_value = mock_timeline
        mock_delete.return_value = True

        response = test_client.delete(f"/api/timeline/{timeline_id}/generation/{generation_id}")

        assert response.status_code == 204


def test_delete_generation_timeline_not_found_404(test_client: TestClient):
    """Test that delete generation returns 404 for nonexistent timeline."""
    timeline_id = uuid4()
    generation_id = uuid4()

    with patch("app.api.timelines.timeline_service.get_timeline_by_id") as mock_get:
        mock_get.return_value = None

        response = test_client.delete(f"/api/timeline/{timeline_id}/generation/{generation_id}")

        assert response.status_code == 404


def test_delete_generation_only_one_remaining_400(test_client: TestClient):
    """Test that delete generation returns 400 when only one generation left."""
    timeline_id = uuid4()
    generation_id = uuid4()

    with patch("app.api.timelines.timeline_service.get_timeline_by_id") as mock_get:
        mock_timeline = MagicMock()
        mock_timeline.id = timeline_id
        mock_timeline.generations = [MagicMock(id=generation_id)]  # Only one generation
        mock_get.return_value = mock_timeline

        response = test_client.delete(f"/api/timeline/{timeline_id}/generation/{generation_id}")

        assert response.status_code == 400


# ============================================================================
# Extend Timeline Tests
# ============================================================================


def test_extend_timeline_not_found_404(test_client: TestClient):
    """Test that extend returns 404 for nonexistent timeline."""
    timeline_id = uuid4()

    with patch("app.api.timelines.timeline_service.get_timeline_by_id") as mock_get:
        mock_get.return_value = None

        response = test_client.post(
            "/api/extend-timeline",
            json={
                "timeline_id": str(timeline_id),
                "additional_years": 10,
                "narrative_mode": "none"
            }
        )

        assert response.status_code == 404


# ============================================================================
# Integration Tests
# ============================================================================


def test_timeline_workflow_integration(job_client, llm_config, mocked_agents):
    """Generate, extend, then delete a persisted timeline."""
    initial = job_client.post("/api/generate-timeline", json={**REQUEST, "narrative_mode": "none"})
    assert initial.status_code == 202, initial.text
    first = terminal_job(job_client, initial.json()["job_id"])
    timeline = result_response(job_client, first).json()
    timeline_id = timeline["id"]
    assert [g["id"] for g in timeline["generations"]] == [first["generation_id"]]

    extension = job_client.post("/api/extend-timeline", json={
        "timeline_id": timeline_id, "additional_years": 10, "narrative_mode": "none",
        "context_mode": "full",
    })
    assert extension.status_code == 202, extension.text
    second = terminal_job(job_client, extension.json()["job_id"])
    assert second["timeline_id"] == timeline_id
    updated = result_response(job_client, second).json()
    assert [g["id"] for g in updated["generations"]] == [first["generation_id"], second["generation_id"]]
    assert job_client.delete(f"/api/timeline/{timeline_id}").status_code == 204
    assert job_client.get(f"/api/timeline/{timeline_id}").status_code == 404

@pytest.mark.parametrize("provider", ["openai", "cliproxy"])
def test_post_generate_timeline_without_provider_connection_returns_409(
    job_client, monkeypatch, llm_config, provider,
):
    async def unexpected_provider_call(*_args, **_kwargs):
        pytest.fail("A disconnected model must not make a provider request")

    from app.services import connections

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", unexpected_provider_call)
    monkeypatch.setattr(connections, "_saved", {})
    for variable in ("OPENAI_API_KEY", "CLIPROXY_BASE_URL", "CLIPROXY_API_KEY"):
        monkeypatch.delenv(variable, raising=False)

    assert job_client.post(f"/api/models/enabled/{provider}", json={"model_id": "test-model"}).status_code == 200
    assert job_client.put("/api/llm-config", json={
        "provider": provider, "model_name": "test-model",
    }).status_code == 200

    response = job_client.post("/api/generate-timeline", json={
        "deviation_date": "1914-06-28",
        "deviation_description": "Test deviation with minimum 20 characters",
        "simulation_years": 10,
        "scenario_type": "local_deviation",
        "narrative_mode": "none",
    })
    assert response.status_code == 409
    assert response.json()["code"] == "not_connected"
    assert response.json()["error"] == "NotConnectedError"
    assert response.json().get("provider") == provider
    assert job_client.get("/api/jobs").json() == []
