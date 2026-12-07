"""
Tests for Skeleton API endpoints.

This module tests:
- Skeleton generation from deviation parameters
- Skeleton retrieval and listing
- Skeleton event editing workflow
- Skeleton approval process
- Report generation from approved skeletons
- Extension skeleton workflows
"""

import json
from uuid import uuid4
from unittest.mock import patch, MagicMock
from starlette.testclient import TestClient
from datetime import datetime, date

from app.services import llm_service
from tests.api.generation_helpers import REQUEST, result_response, terminal_job


# ============================================================================
# Skeleton Generation Tests
# ============================================================================


def test_generate_skeleton_invalid_date_400(test_client: TestClient):
    """Test that generate skeleton rejects invalid dates."""
    response = test_client.post(
        "/api/generate-skeleton",
        json={
            "deviation_date": "2050-01-01",  # Future date
            "deviation_description": "Test deviation with minimum 20 characters",
            "simulation_years": 10,
            "scenario_type": "local_deviation"
        }
    )

    assert response.status_code in [400, 422]


# ============================================================================
# Get Skeletons Tests
# ============================================================================


def test_get_all_skeletons_returns_200(test_client: TestClient):
    """Test that get all skeletons returns 200 OK."""
    with patch("app.api.skeletons.skeleton_service.get_all_skeletons") as mock_get:
        mock_get.return_value = []

        response = test_client.get("/api/skeletons")

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)


def test_get_skeleton_by_id_returns_200(test_client: TestClient):
    """Test that get skeleton by ID returns 200 OK."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.get_skeleton") as mock_get:
        from app.models import SkeletonType, SkeletonStatus, ScenarioType
        now = datetime.utcnow()
        mock_get.return_value = MagicMock(
            id=skeleton_id,
            context_mode=None,
            narrative_mode=None,
            narrative_custom_pov=None,
            expected_parent_generation_id=None,
            timeline_id=None,
            generation_id=None,
            skeleton_type=SkeletonType.TIMELINE_DRAFT,
            status=SkeletonStatus.PENDING,
            deviation_date=date(1914, 6, 28),
            deviation_description="Test",
            scenario_type=ScenarioType.LOCAL_DEVIATION,
            parent_timeline_id=None,
            extension_start_year=None,
            extension_end_year=None,
            branch_point_year=None,
            branch_deviation_description=None,
            model_provider="google",
            model_name="gemini",
            generated_at=now,
            approved_at=None,
            created_at=now,
            updated_at=now,
            events=[]
        )

        response = test_client.get(f"/api/skeleton/{skeleton_id}")

        assert response.status_code == 200


def test_get_skeleton_not_found_404(test_client: TestClient):
    """Test that get skeleton returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.get_skeleton") as mock_get:
        mock_get.return_value = None

        response = test_client.get(f"/api/skeleton/{skeleton_id}")

        assert response.status_code == 404


# ============================================================================
# Update Skeleton Events Tests
# ============================================================================


def test_update_skeleton_events_returns_200(test_client: TestClient):
    """Test that update skeleton events returns 200 OK."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.update_skeleton_events") as mock_update:
        from app.models import SkeletonType, SkeletonStatus, ScenarioType
        now = datetime.utcnow()
        mock_update.return_value = MagicMock(
            id=skeleton_id,
            context_mode=None,
            narrative_mode=None,
            narrative_custom_pov=None,
            expected_parent_generation_id=None,
            timeline_id=None,
            generation_id=None,
            skeleton_type=SkeletonType.TIMELINE_DRAFT,
            status=SkeletonStatus.EDITING,
            deviation_date=date(1914, 6, 28),
            deviation_description="Test",
            scenario_type=ScenarioType.LOCAL_DEVIATION,
            parent_timeline_id=None,
            extension_start_year=None,
            extension_end_year=None,
            branch_point_year=None,
            branch_deviation_description=None,
            model_provider="google",
            model_name="gemini",
            generated_at=now,
            approved_at=None,
            created_at=now,
            updated_at=now,
            events=[]
        )

        response = test_client.put(
            f"/api/skeleton/{skeleton_id}/events",
            json={
                "events_update": [],
                "deleted_event_ids": []
            }
        )

        assert response.status_code == 200


def test_update_skeleton_events_not_found_404(test_client: TestClient):
    """Test that update returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.update_skeleton_events") as mock_update:
        mock_update.return_value = None

        response = test_client.put(
            f"/api/skeleton/{skeleton_id}/events",
            json={
                "events_update": [],
                "deleted_event_ids": []
            }
        )

        assert response.status_code == 404


# ============================================================================
# Approve Skeleton Tests
# ============================================================================


def test_approve_skeleton_returns_200(test_client: TestClient):
    """Test that approve skeleton returns 200 OK."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.approve_skeleton") as mock_approve:
        from app.models import SkeletonType, SkeletonStatus, ScenarioType
        now = datetime.utcnow()
        mock_approve.return_value = MagicMock(
            id=skeleton_id,
            context_mode=None,
            narrative_mode=None,
            narrative_custom_pov=None,
            expected_parent_generation_id=None,
            timeline_id=None,
            generation_id=None,
            skeleton_type=SkeletonType.TIMELINE_DRAFT,
            status=SkeletonStatus.APPROVED,
            deviation_date=date(1914, 6, 28),
            deviation_description="Test",
            scenario_type=ScenarioType.LOCAL_DEVIATION,
            parent_timeline_id=None,
            extension_start_year=None,
            extension_end_year=None,
            branch_point_year=None,
            branch_deviation_description=None,
            model_provider="google",
            model_name="gemini",
            generated_at=now,
            approved_at=now,
            created_at=now,
            updated_at=now,
            events=[]
        )

        response = test_client.post(f"/api/skeleton/{skeleton_id}/approve")

        assert response.status_code == 200


def test_approve_skeleton_not_found_404(test_client: TestClient):
    """Test that approve returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.approve_skeleton") as mock_approve:
        mock_approve.return_value = None

        response = test_client.post(f"/api/skeleton/{skeleton_id}/approve")

        assert response.status_code == 404


# ============================================================================
# Generate from Skeleton Tests
# ============================================================================


def test_generate_from_skeleton_not_found_404(test_client: TestClient):
    """Test that generate returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.get_skeleton") as mock_get:
        mock_get.return_value = None

        response = test_client.post(
            "/api/generate-from-skeleton",
            json={
                "skeleton_id": str(skeleton_id),
                "narrative_mode": "none"
            }
        )

        assert response.status_code == 404


# ============================================================================
# Delete Skeleton Tests
# ============================================================================


def test_delete_skeleton_returns_204(test_client: TestClient):
    """Test that delete skeleton returns 204 No Content."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.delete_skeleton") as mock_delete:
        mock_delete.return_value = True

        response = test_client.delete(f"/api/skeleton/{skeleton_id}")

        assert response.status_code == 204


def test_delete_skeleton_not_found_404(test_client: TestClient):
    """Test that delete returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.skeletons.skeleton_service.delete_skeleton") as mock_delete:
        mock_delete.return_value = False

        response = test_client.delete(f"/api/skeleton/{skeleton_id}")

        assert response.status_code == 404


# ============================================================================
# Workflow Integration Tests
# ============================================================================


def test_skeleton_workflow_integration(job_client, llm_config, mocked_agents):
    """The reviewed draft becomes the persisted report's source skeleton."""
    draft = job_client.post("/api/generate-skeleton", json={**REQUEST, "narrative_mode": "none"})
    assert draft.status_code == 202, draft.text
    draft_job = terminal_job(job_client, draft.json()["job_id"])
    skeleton_id = result_response(job_client, draft_job).json()["id"]

    approval = job_client.post(f"/api/skeleton/{skeleton_id}/approve")
    assert approval.status_code == 200, approval.text
    assert approval.json()["status"] == "approved"

    report = job_client.post("/api/generate-from-skeleton", json={
        "skeleton_id": skeleton_id, "narrative_mode": "none",
    })
    assert report.status_code == 202, report.text
    report_job = terminal_job(job_client, report.json()["job_id"])
    timeline = result_response(job_client, report_job).json()
    assert timeline["generations"][0]["source_skeleton_id"] == skeleton_id
    assert job_client.get(f"/api/skeleton/{skeleton_id}").json()["timeline_id"] == timeline["id"]


def test_post_generate_from_skeleton_requires_renewed_approval(job_client, llm_config, mocked_agents, monkeypatch):
    draft = job_client.post("/api/generate-skeleton", json={**REQUEST, "narrative_mode": "none"})
    skeleton = result_response(job_client, terminal_job(job_client, draft.json()["job_id"])).json()
    path = f"/api/skeleton/{skeleton['id']}"
    job_request = {"skeleton_id": skeleton["id"], "narrative_mode": "none"}

    approval = job_client.post(f"{path}/approve")
    assert approval.status_code == 200
    event = {**skeleton["events"][0], "description": "Revised event for the report."}
    edit = job_client.put(f"{path}/events", json={"events_update": [event]})
    assert edit.status_code == 200, edit.text

    rejected = job_client.post("/api/generate-from-skeleton", json=job_request)
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["code"] == "draft_changed"
    assert edit.json()["revision"] == 2
    assert edit.json()["approved_revision"] == 1

    stale_approval = job_client.post(f"{path}/approve", params={"revision": 1})
    assert stale_approval.status_code == 409, stale_approval.text
    approval = job_client.post(f"{path}/approve", params={"revision": 2})
    assert approval.json()["approved_revision"] == 2
    rejected = job_client.post("/api/generate-from-skeleton", json={**job_request, "revision": 1})
    assert rejected.status_code == 409, rejected.text
    provider_inputs = []
    real_model = llm_service.resolve_model

    async def resolve(db, agent_type):
        model = await real_model(db, agent_type)
        if agent_type.value == "skeleton_historian":
            send = model.request

            async def capture(messages, *args, **kwargs):
                provider_inputs.extend(messages)
                return await send(messages, *args, **kwargs)

            monkeypatch.setattr(model, "request", capture)
        return model

    monkeypatch.setattr(llm_service, "resolve_model", resolve)
    report = job_client.post("/api/generate-from-skeleton", json={**job_request, "revision": 2})
    assert report.status_code == 202, report.text
    timeline = result_response(job_client, terminal_job(job_client, report.json()["job_id"])).json()
    assert "Revised event for the report." in repr(provider_inputs)
    assert skeleton["events"][0]["description"] not in repr(provider_inputs)

    changed_again = {**event, "description": "Unapproved change after the report."}
    assert job_client.put(f"{path}/events", json={"events_update": [changed_again]}).status_code == 200
    snapshot = job_client.get(f"/api/timelines/{timeline['id']}/skeleton-snapshot").json()
    assert snapshot["revision"] == snapshot["approved_revision"] == 2
    assert snapshot["events"][0]["description"] == "Revised event for the report."
    # The same snapshot by generation id; an unknown generation has none.
    generation_id = timeline["generations"][0]["id"]
    by_generation = job_client.get(
        f"/api/timelines/{timeline['id']}/skeleton-snapshot", params={"generation_id": generation_id}
    )
    assert by_generation.status_code == 200, by_generation.text
    assert by_generation.json()["events"] == snapshot["events"]
    unknown = job_client.get(
        f"/api/timelines/{timeline['id']}/skeleton-snapshot", params={"generation_id": str(uuid4())}
    )
    assert unknown.status_code == 404

    archive = job_client.get(f"/api/timeline/{timeline['id']}/export").json()
    saved = archive["timeline"]["generations"][0]["skeleton_snapshot"]
    assert saved["revision"] == 2
    for legacy in (False, True):
        if legacy:
            saved["status"] = "generated"
            del saved["revision"], saved["approved_revision"]
        restored = job_client.post("/api/timeline/import", files={
            "file": ("draft.devtl", json.dumps(archive), "application/json"),
        })
        assert restored.status_code == 201, restored.text
        new_id = restored.json()["id"]
        snapshot = job_client.get(f"/api/timelines/{new_id}/skeleton-snapshot").json()
        assert snapshot["status"] == "approved"
        assert snapshot["revision"] == snapshot["approved_revision"] == (1 if legacy else 2)
        assert snapshot["events"][0]["description"] == "Revised event for the report."


def test_skeleton_snapshot_is_404_for_a_timeline_not_made_from_a_skeleton(test_client, timeline_with_generation):
    response = test_client.get(f"/api/timelines/{timeline_with_generation.id}/skeleton-snapshot")
    assert response.status_code == 404

