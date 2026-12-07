"""
Image Generation API endpoints.

This module handles:
- Image prompt skeleton generation and management
- Image prompt editing and approval workflow
- Image generation from approved prompts
- Timeline image retrieval and deletion
"""

import logging
from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import (
    ImagePromptSkeletonCreate,
    ImagePromptSkeletonResponse,
    ImagePromptUpdate,
    TimelineImageResponse,
    GenerateImagesRequest,
    GenerationJobAccepted,
)
from app.services import media_service, timeline_service
from app.services.generation_jobs import IdempotencyKey, submit_operation

logger = logging.getLogger(__name__)

# Create router with /api prefix
router = APIRouter(prefix="/api", tags=["image-generation"])


@router.post("/image-prompts/generate", response_model=GenerationJobAccepted, status_code=202)
async def generate_image_prompts_endpoint(
    request: ImagePromptSkeletonCreate,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = IdempotencyKey,
):
    return await submit_operation(db, background, "generate-image-prompts", request, idempotency_key)


@router.get("/image-prompts/{skeleton_id}", response_model=ImagePromptSkeletonResponse)
async def get_image_prompt_skeleton_endpoint(skeleton_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Get an image prompt skeleton by ID.

    Args:
        skeleton_id: Skeleton UUID

    Returns:
        ImagePromptSkeletonResponse: Skeleton with prompts

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.debug(f"Retrieving image prompt skeleton: {skeleton_id}")

    skeleton = await media_service.get_image_prompt_skeleton(db, skeleton_id)

    if not skeleton:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image prompt skeleton with ID {skeleton_id} not found",
        )

    return skeleton


@router.get(
    "/timelines/{timeline_id}/image-prompts", response_model=List[ImagePromptSkeletonResponse]
)
async def get_timeline_image_prompts_endpoint(
    timeline_id: UUID, db: AsyncSession = Depends(get_db)
):
    """
    Get all image prompt skeletons for a timeline.

    Args:
        timeline_id: Timeline UUID

    Returns:
        List[ImagePromptSkeletonResponse]: List of skeletons for the timeline

    Raises:
        HTTPException: 404 if timeline not found
    """
    logger.debug(f"Retrieving image prompt skeletons for timeline: {timeline_id}")

    # Verify timeline exists
    db_timeline = await timeline_service.get_timeline_by_id(db, timeline_id)
    if not db_timeline:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Timeline with ID {timeline_id} not found",
        )

    skeletons = await media_service.get_image_prompt_skeletons_by_timeline(db, timeline_id)
    return skeletons


@router.put("/image-prompts/{skeleton_id}", response_model=ImagePromptSkeletonResponse)
async def update_image_prompts_endpoint(
    skeleton_id: UUID,
    prompts_update: List[ImagePromptUpdate],
    deleted_prompt_indices: List[int] = [],
    db: AsyncSession = Depends(get_db),
):
    """
    Update image prompts (create, update, delete).

    Allows user to edit the image prompts before generating actual images.

    Args:
        skeleton_id: Skeleton UUID
        prompts_update: List of prompts to create or update
        deleted_prompt_indices: List of prompt indices to delete

    Returns:
        ImagePromptSkeletonResponse: Updated skeleton with prompts

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.info(
        f"Updating image prompt skeleton {skeleton_id}: {len(prompts_update)} prompts, "
        f"{len(deleted_prompt_indices)} deletions"
    )

    skeleton = await media_service.update_image_prompts(
        db=db,
        skeleton_id=skeleton_id,
        prompts_update=prompts_update,
        deleted_prompt_indices=deleted_prompt_indices,
    )

    if not skeleton:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image prompt skeleton with ID {skeleton_id} not found",
        )

    await db.commit()
    logger.info(f"Image prompt skeleton {skeleton_id} updated successfully")

    return skeleton


@router.post("/image-prompts/{skeleton_id}/approve", response_model=ImagePromptSkeletonResponse)
async def approve_image_prompt_skeleton_endpoint(
    skeleton_id: UUID, db: AsyncSession = Depends(get_db), revision: int | None = Query(default=None, ge=1),
):
    """
    Mark image prompt skeleton as approved by user.

    Args:
        skeleton_id: Skeleton UUID

    Returns:
        ImagePromptSkeletonResponse: Approved skeleton

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.info(f"Approving image prompt skeleton: {skeleton_id}")

    skeleton = await media_service.approve_image_prompt_skeleton(db, skeleton_id, revision)

    if not skeleton:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image prompt skeleton with ID {skeleton_id} not found",
        )

    await db.commit()
    logger.info(f"Image prompt skeleton {skeleton_id} approved")

    return skeleton


@router.post("/images/generate", response_model=GenerationJobAccepted, status_code=202)
async def generate_images_endpoint(
    request: GenerateImagesRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = IdempotencyKey,
):
    return await submit_operation(db, background, "generate-images", request, idempotency_key)


@router.get("/timelines/{timeline_id}/images", response_model=List[TimelineImageResponse])
async def get_timeline_images_endpoint(
    timeline_id: UUID, generation_id: Optional[UUID] = None, db: AsyncSession = Depends(get_db)
):
    """
    Get all images for a timeline, optionally filtered by generation.

    Args:
        timeline_id: Timeline UUID
        generation_id: Optional generation UUID to filter by

    Returns:
        List[TimelineImageResponse]: List of timeline images

    Raises:
        HTTPException: 404 if timeline not found
    """
    logger.debug(
        f"Retrieving images for timeline: {timeline_id}"
        f"{f' (generation: {generation_id})' if generation_id else ''}"
    )

    # Verify timeline exists
    db_timeline = await timeline_service.get_timeline_by_id(db, timeline_id)
    if not db_timeline:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Timeline with ID {timeline_id} not found",
        )

    # Get images - filter by generation if specified, otherwise get all for timeline
    if generation_id:
        images = await media_service.get_media_by_generation(db, generation_id)
    else:
        images = await media_service.get_media_by_timeline(db, timeline_id)

    return images


@router.delete("/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_timeline_image_endpoint(image_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Delete a timeline image.

    Args:
        image_id: Image UUID

    Raises:
        HTTPException: 404 if image not found
    """
    logger.info(f"Deleting media (image): {image_id}")

    deleted = await media_service.delete_media(db, image_id)

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Media with ID {image_id} not found"
        )

    await db.commit()
    logger.info(f"Media (image) {image_id} deleted")


@router.delete("/image-prompts/{skeleton_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_image_prompt_skeleton_endpoint(
    skeleton_id: UUID, db: AsyncSession = Depends(get_db)
):
    """
    Delete an image prompt skeleton.

    Args:
        skeleton_id: Skeleton UUID

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.info(f"Deleting image prompt skeleton: {skeleton_id}")

    deleted = await media_service.delete_image_prompt_skeleton(db, skeleton_id)

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image prompt skeleton with ID {skeleton_id} not found",
        )

    await db.commit()
    logger.info(f"Image prompt skeleton {skeleton_id} deleted")
