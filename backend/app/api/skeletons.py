"""
Skeleton API endpoints.

This module handles:
- Skeleton generation from deviation parameters
- Extension skeleton generation
- Skeleton event editing and approval
- Timeline generation from approved skeletons
- Timeline extension from approved extension skeletons
"""

import logging
from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import (
    TimelineCreationRequest,
    SkeletonResponse,
    SkeletonEventsUpdateRequest,
    TimelineExtensionRequest,
    GenerateFromSkeletonRequest,
    ExtendFromSkeletonRequest,
    GenerationJobAccepted,
)
from app.services import generation_jobs, skeleton_service

logger = logging.getLogger(__name__)

# Create router with /api prefix
router = APIRouter(prefix="/api", tags=["skeleton-timelines"])


@router.post("/generate-skeleton", response_model=GenerationJobAccepted, status_code=status.HTTP_202_ACCEPTED)
async def generate_skeleton_endpoint(
    request: TimelineCreationRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return await generation_jobs.submit(db, background, "generate-skeleton", request, idempotency_key)


@router.get("/skeletons", response_model=List[SkeletonResponse])
async def get_all_skeletons_endpoint(db: AsyncSession = Depends(get_db)):
    """
    Get all skeleton timelines sorted by created date (newest first).

    Returns:
        List[SkeletonResponse]: List of all skeletons with their events
    """
    logger.debug("Retrieving all skeletons")
    skeletons = await skeleton_service.get_all_skeletons(db)
    return skeletons


@router.get("/skeleton/{skeleton_id}", response_model=SkeletonResponse)
async def get_skeleton_endpoint(skeleton_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Retrieve a skeleton by ID.

    Args:
        skeleton_id: Skeleton UUID

    Returns:
        SkeletonResponse: Skeleton with all events

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.debug(f"Retrieving skeleton: {skeleton_id}")

    skeleton = await skeleton_service.get_skeleton(db, skeleton_id)

    if not skeleton:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skeleton with ID {skeleton_id} not found",
        )

    return skeleton


@router.put("/skeleton/{skeleton_id}/events", response_model=SkeletonResponse)
async def update_skeleton_events_endpoint(
    skeleton_id: UUID, request: SkeletonEventsUpdateRequest, db: AsyncSession = Depends(get_db)
):
    """
    Update skeleton events (create, update, delete).

    Allows user to edit the skeleton before generating the full report.

    Args:
        skeleton_id: Skeleton UUID
        request: Update request with events and deletions

    Returns:
        SkeletonResponse: Updated skeleton

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.info(
        f"Updating skeleton {skeleton_id}: {len(request.events_update)} events, "
        f"{len(request.deleted_event_ids)} deletions"
    )

    skeleton = await skeleton_service.update_skeleton_events(
        db=db,
        skeleton_id=skeleton_id,
        events_update=request.events_update,
        deleted_event_ids=request.deleted_event_ids,
    )

    if not skeleton:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skeleton with ID {skeleton_id} not found",
        )

    await db.commit()
    logger.info(f"Skeleton {skeleton_id} updated successfully")

    return skeleton


@router.post("/skeleton/{skeleton_id}/approve", response_model=SkeletonResponse)
async def approve_skeleton_endpoint(
    skeleton_id: UUID, db: AsyncSession = Depends(get_db), revision: int | None = Query(default=None, ge=1),
):
    """
    Mark skeleton as approved by user.

    Args:
        skeleton_id: Skeleton UUID

    Returns:
        SkeletonResponse: Approved skeleton

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.debug(f"Approving skeleton: {skeleton_id}")

    skeleton = await skeleton_service.approve_skeleton(db, skeleton_id, revision)

    if not skeleton:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skeleton with ID {skeleton_id} not found",
        )

    await db.commit()
    logger.debug(f"Skeleton {skeleton_id} approved")

    return skeleton


@router.post("/generate-from-skeleton", response_model=GenerationJobAccepted, status_code=status.HTTP_202_ACCEPTED)
async def generate_from_skeleton_endpoint(
    request: GenerateFromSkeletonRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return await generation_jobs.submit(db, background, "generate-from-skeleton", request, idempotency_key)


@router.delete("/skeleton/{skeleton_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_skeleton_endpoint(skeleton_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Delete a skeleton and all its events.

    Args:
        skeleton_id: Skeleton UUID

    Raises:
        HTTPException: 404 if skeleton not found
    """
    logger.info(f"Deleting skeleton: {skeleton_id}")

    deleted = await skeleton_service.delete_skeleton(db, skeleton_id)

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skeleton with ID {skeleton_id} not found",
        )

    await db.commit()
    logger.info(f"Skeleton {skeleton_id} deleted")


@router.post("/generate-extension-skeleton", response_model=GenerationJobAccepted, status_code=status.HTTP_202_ACCEPTED)
async def generate_extension_skeleton_endpoint(
    request: TimelineExtensionRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return await generation_jobs.submit(db, background, "generate-extension-skeleton", request, idempotency_key)


@router.post("/extend-from-skeleton", response_model=GenerationJobAccepted, status_code=status.HTTP_202_ACCEPTED)
async def extend_from_skeleton_endpoint(
    request: ExtendFromSkeletonRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return await generation_jobs.submit(db, background, "extend-from-skeleton", request, idempotency_key)


@router.get("/timelines/{timeline_id}/skeleton-snapshot")
async def get_timeline_skeleton_snapshot(
    timeline_id: UUID, generation_id: Optional[UUID] = None, db: AsyncSession = Depends(get_db)
):
    """
    Get the skeleton events snapshot used to generate a timeline or specific generation.

    Returns the immutable snapshot of skeleton events that were used when
    this timeline or generation was generated.

    Args:
        timeline_id: Timeline UUID
        generation_id: Optional generation UUID

    Returns:
        dict: Snapshot data with skeleton events and metadata

    Raises:
        HTTPException: 404 if timeline/generation not found or was not generated from skeleton
    """
    if generation_id:
        logger.debug(f"Retrieving skeleton snapshot for generation {generation_id} in timeline {timeline_id}")
    else:
        logger.debug(f"Retrieving skeleton snapshot for timeline {timeline_id}")

    try:
        snapshot = await skeleton_service.get_skeleton_snapshot(
            db=db, timeline_id=timeline_id, generation_id=generation_id
        )

        if not snapshot:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No skeleton snapshot found for this timeline/generation",
            )

        return snapshot

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrieving skeleton snapshot: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve skeleton snapshot",
        )
