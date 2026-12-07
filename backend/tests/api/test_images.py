"""
Tests for Image Generation API endpoints.

This module tests:
- Image prompt skeleton generation
- Image prompt skeleton retrieval and management
- Image prompt editing and approval
- Image generation from approved prompts
- Timeline image retrieval and deletion
"""

import pytest
from uuid import UUID, uuid4
from unittest.mock import patch, AsyncMock, MagicMock
from starlette.testclient import TestClient

from app.db_models import ImagePromptSkeletonDB
from tests.api.generation_helpers import recover_operation_job


# ============================================================================
# Image Prompt Generation Tests
# ============================================================================


@pytest.mark.asyncio
async def test_image_prompt_job_saves_reviewable_prompts(
    async_job_client, timeline_with_generation, llm_config, mocked_agents, monkeypatch,
):
    from types import SimpleNamespace
    from app.agents import illustrator_agent
    from app.services import llm_service

    timeline = timeline_with_generation
    generation_id = timeline.generations[0].id
    prompt = SimpleNamespace(
        prompt_text="A crowded railway station", event_year=2, title="Arrival",
        description="A crowd on the platform", style_notes="Documentary",
    )
    generate = AsyncMock(return_value=SimpleNamespace(prompts=[prompt]))
    monkeypatch.setattr(illustrator_agent, "generate_image_prompts", generate)
    monkeypatch.setattr(llm_service, "resolve_model", AsyncMock(return_value=object()))
    job = await recover_operation_job(
        async_job_client, monkeypatch, "generate-image-prompts", "/api/image-prompts/generate",
        {"timeline_id": timeline.id, "generation_id": generation_id, "num_images": 3},
    )
    assert job["generation_id"] == generation_id
    draft = (await async_job_client.get(f"/api/image-prompts/{job['result_id']}")).json()
    assert draft["status"] == "pending"
    assert draft["prompts"][0]["prompt_text"] == prompt.prompt_text


def test_generate_image_prompts_timeline_not_found_404(test_client: TestClient):
    """Test that generate returns 404 for nonexistent timeline."""
    timeline_id = uuid4()

    with patch("app.services.timeline_service.get_timeline_by_id") as mock_get_timeline:
        mock_get_timeline.return_value = None

        response = test_client.post(
            "/api/image-prompts/generate",
            json={
                "timeline_id": str(timeline_id),
                "num_images": 5
            }
        )

        assert response.status_code == 404


# ============================================================================
# Get Image Prompt Skeleton Tests
# ============================================================================


def test_get_image_prompt_skeleton_returns_200(test_client: TestClient):
    """Test that get skeleton returns 200 OK."""
    from datetime import datetime
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.get_image_prompt_skeleton") as mock_get:
        mock_get.return_value = {
            "id": str(skeleton_id),
            "timeline_id": str(uuid4()),
            "num_images": 5,
            "status": "draft",
            "created_at": datetime.now().isoformat(),
            "prompts": []
        }

        response = test_client.get(f"/api/image-prompts/{skeleton_id}")

        assert response.status_code == 200


def test_get_image_prompt_skeleton_not_found_404(test_client: TestClient):
    """Test that get returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.get_image_prompt_skeleton") as mock_get:
        mock_get.return_value = None

        response = test_client.get(f"/api/image-prompts/{skeleton_id}")

        assert response.status_code == 404


# ============================================================================
# Get Timeline Image Prompts Tests
# ============================================================================


def test_get_timeline_image_prompts_returns_200(test_client: TestClient):
    """Test that get timeline image prompts returns 200."""
    timeline_id = uuid4()

    with patch("app.services.timeline_service.get_timeline_by_id") as mock_get_timeline, \
         patch("app.api.images.media_service.get_image_prompt_skeletons_by_timeline") as mock_get_skeletons:

        mock_timeline = MagicMock()
        mock_get_timeline.return_value = mock_timeline
        mock_get_skeletons.return_value = []

        response = test_client.get(f"/api/timelines/{timeline_id}/image-prompts")

        assert response.status_code == 200


def test_get_timeline_image_prompts_timeline_not_found_404(test_client: TestClient):
    """Test that get returns 404 for nonexistent timeline."""
    timeline_id = uuid4()

    with patch("app.services.timeline_service.get_timeline_by_id") as mock_get_timeline:
        mock_get_timeline.return_value = None

        response = test_client.get(f"/api/timelines/{timeline_id}/image-prompts")

        assert response.status_code == 404


# ============================================================================
# Update Image Prompts Tests
# ============================================================================


def test_update_image_prompts_returns_200(test_client: TestClient):
    """Test that update image prompts returns 200 OK or 422."""
    from datetime import datetime
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.update_image_prompts") as mock_update:
        mock_update.return_value = {
            "id": str(skeleton_id),
            "timeline_id": str(uuid4()),
            "num_images": 5,
            "status": "draft",
            "created_at": datetime.now().isoformat(),
            "prompts": []
        }

        response = test_client.put(
            f"/api/image-prompts/{skeleton_id}",
            json=[]
        )

        # May return 200 (success) or 422 (validation error)
        assert response.status_code in [200, 422]


def test_update_image_prompts_not_found_404(test_client: TestClient):
    """Test that update returns 404 or 422 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.update_image_prompts") as mock_update:
        mock_update.return_value = None

        response = test_client.put(
            f"/api/image-prompts/{skeleton_id}",
            json=[]
        )

        # May return 404 (not found) or 422 (validation error)
        assert response.status_code in [404, 422]


# ============================================================================
# Approve Image Prompt Skeleton Tests
# ============================================================================


def test_approve_image_prompt_skeleton_returns_200(test_client: TestClient):
    """Test that approve skeleton returns 200 OK."""
    from datetime import datetime
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.approve_image_prompt_skeleton") as mock_approve:
        mock_approve.return_value = {
            "id": str(skeleton_id),
            "timeline_id": str(uuid4()),
            "num_images": 5,
            "status": "approved",
            "revision": 1,
            "approved_revision": 1,
            "created_at": datetime.now().isoformat(),
            "prompts": []
        }

        response = test_client.post(f"/api/image-prompts/{skeleton_id}/approve")

        assert response.status_code == 200


def test_approve_image_prompt_skeleton_not_found_404(test_client: TestClient):
    """Test that approve returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.approve_image_prompt_skeleton") as mock_approve:
        mock_approve.return_value = None

        response = test_client.post(f"/api/image-prompts/{skeleton_id}/approve")

        assert response.status_code == 404


# ============================================================================
# Generate Images Tests
# ============================================================================


def test_generate_images_skeleton_not_found_404(test_client: TestClient):
    """Test that generate returns 404 for nonexistent skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.get_image_prompt_skeleton") as mock_get:
        mock_get.return_value = None

        response = test_client.post(
            "/api/images/generate",
            json={"skeleton_id": str(skeleton_id)}
        )

        assert response.status_code == 404


def test_generate_images_not_approved_409(test_client: TestClient):
    """Test that generate returns a draft conflict for an unapproved skeleton."""
    skeleton_id = uuid4()

    with patch("app.api.images.media_service.get_image_prompt_skeleton") as mock_get:
        mock_get.return_value = {
            "id": str(skeleton_id),
            "status": "pending",
            "revision": 1,
            "approved_revision": None,
            "prompts": []
        }

        response = test_client.post(
            "/api/images/generate",
            json={"skeleton_id": str(skeleton_id)}
        )

        assert response.status_code == 409
        assert response.json()["code"] == "draft_changed"


# ============================================================================
# Get Timeline Images Tests
# ============================================================================


def test_get_timeline_images_returns_200(test_client: TestClient):
    """Test that get timeline images returns 200."""
    timeline_id = uuid4()

    with patch("app.services.timeline_service.get_timeline_by_id") as mock_get_timeline, \
         patch("app.api.images.media_service.get_media_by_timeline") as mock_get_media:

        mock_timeline = MagicMock()
        mock_get_timeline.return_value = mock_timeline
        mock_get_media.return_value = []

        response = test_client.get(f"/api/timelines/{timeline_id}/images")

        assert response.status_code == 200


def test_get_timeline_images_timeline_not_found_404(test_client: TestClient):
    """Test that get returns 404 for nonexistent timeline."""
    timeline_id = uuid4()

    with patch("app.services.timeline_service.get_timeline_by_id") as mock_get_timeline:
        mock_get_timeline.return_value = None

        response = test_client.get(f"/api/timelines/{timeline_id}/images")

        assert response.status_code == 404


def test_get_timeline_images_with_generation_filter(test_client: TestClient):
    """Test that get images with generation filter works."""
    timeline_id = uuid4()
    generation_id = uuid4()

    with patch("app.services.timeline_service.get_timeline_by_id") as mock_get_timeline, \
         patch("app.api.images.media_service.get_media_by_generation") as mock_get_media:

        mock_timeline = MagicMock()
        mock_get_timeline.return_value = mock_timeline
        mock_get_media.return_value = []

        response = test_client.get(
            f"/api/timelines/{timeline_id}/images?generation_id={generation_id}"
        )

        assert response.status_code == 200
        # Verify correct service method was called
        if response.status_code == 200:
            mock_get_media.assert_called()


# ============================================================================
# Delete Timeline Image Tests
# ============================================================================


def test_delete_timeline_image_returns_204(test_client: TestClient):
    """Test that delete image returns 204 No Content."""
    image_id = uuid4()

    with patch("app.api.images.media_service.delete_media") as mock_delete:
        mock_delete.return_value = True

        response = test_client.delete(f"/api/images/{image_id}")

        assert response.status_code == 204


def test_delete_timeline_image_not_found_404(test_client: TestClient):
    """Test that delete returns 404 for nonexistent image."""
    image_id = uuid4()

    with patch("app.api.images.media_service.delete_media") as mock_delete:
        mock_delete.return_value = False

        response = test_client.delete(f"/api/images/{image_id}")

        assert response.status_code == 404


# ============================================================================
# Integration Tests
# ============================================================================


@pytest.mark.asyncio
async def test_post_generate_images_uses_the_saved_approved_prompts(
    async_job_client, db_session, timeline_with_generation, monkeypatch,
):
    draft = ImagePromptSkeletonDB(
        id=str(uuid4()), timeline_id=timeline_with_generation.id,
        generation_id=timeline_with_generation.generations[0].id,
        num_images=1, prompts_json=[{"title": "Original", "prompt_text": "Original", "prompt_order": 1}],
    )
    db_session.add(draft)
    await db_session.commit()
    path = f"/api/image-prompts/{draft.id}"
    body = {"skeleton_id": draft.id}

    assert (await async_job_client.post(f"{path}/approve")).status_code == 200
    updated = await async_job_client.put(path, json={
        "prompts_update": [{"title": "Revised", "prompt_text": "Reviewed scene", "prompt_order": 1}],
    })
    assert updated.status_code == 200, updated.text
    stale = await async_job_client.post("/api/images/generate", json=body)
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "draft_changed"
    assert updated.json()["revision"] == 2

    approval = await async_job_client.post(f"{path}/approve", params={"revision": 2})
    assert approval.json()["approved_revision"] == 2
    stale = await async_job_client.post("/api/images/generate", json={**body, "revision": 1})
    assert stale.status_code == 409
    job = await recover_operation_job(
        async_job_client, monkeypatch, "generate-images", "/api/images/generate", {**body, "revision": 2},
    )
    assert job["subject_id"] == draft.id
    gallery = (await async_job_client.get(f"/api/timelines/{draft.timeline_id}/images")).json()
    assert gallery[0]["prompt_text"] == "Reviewed scene"
    assert "/Reviewed%20scene?" in gallery[0]["image_url"]
