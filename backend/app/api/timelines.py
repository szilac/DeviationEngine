"""
Timeline API Router

This module handles all timeline-related endpoints including:
- Timeline generation from deviation parameters
- Timeline listing and retrieval
- Timeline extension
- Timeline and generation deletion
- Skeleton snapshot retrieval
"""

import logging
from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text

from app.database import get_db
from app.models import (
    Timeline,
    TimelineListItem,
    TimelineCreationRequest,
    TimelineExtensionRequest,
    GenerationJobAccepted,
)
from app.db_models import GenerationDB as GenerationDB
from app.services import generation_jobs, timeline_service, skeleton_service
from app.exceptions import TimelineNotFoundError

router = APIRouter(prefix="/api", tags=["timelines"])
logger = logging.getLogger(__name__)


@router.post("/generate-timeline", response_model=GenerationJobAccepted, status_code=status.HTTP_202_ACCEPTED)
async def generate_timeline_endpoint(
    request: TimelineCreationRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return await generation_jobs.submit(db, background, "generate-timeline", request, idempotency_key)


# ============================================================================
# Timeline Retrieval
# ============================================================================


@router.get(
    "/timelines",
    response_model=List[TimelineListItem],
)
async def list_timelines(db: AsyncSession = Depends(get_db)):
    """
    List all generated timelines.

    Returns simplified timeline information for all stored timelines.

    Returns:
        List[TimelineListItem]: List of timeline summaries with basic info
    """
    db_timelines = await timeline_service.get_all_timelines(db)
    logger.debug(f"Listing {len(db_timelines)} timelines")

    # Audio scripts per timeline in one query: unpack each script's generation_ids JSON array,
    # join the generations, count each script once per timeline.
    counts = await db.execute(text(
        "SELECT g.timeline_id, COUNT(DISTINCT s.id) "
        "FROM audio_scripts s, json_each(s.generation_ids) j "
        "JOIN generations g ON g.id = j.value "
        "GROUP BY g.timeline_id"
    ))
    audio_script_counts = dict(counts.all())

    timeline_list = []

    for db_timeline in db_timelines:
        audio_script_count = audio_script_counts.get(str(db_timeline.id), 0)

        timeline_list.append(
            TimelineListItem(
                id=db_timeline.id,
                parent_timeline_id=db_timeline.parent_timeline_id,
                branch_point_year=db_timeline.branch_point_year,
                root_deviation_date=db_timeline.root_deviation_date,
                root_deviation_description=db_timeline.root_deviation_description,
                scenario_type=db_timeline.scenario_type,
                timeline_name=db_timeline.timeline_name,
                total_years_simulated=max((g.end_year for g in db_timeline.generations), default=0),
                generation_count=len(db_timeline.generations),
                audio_script_count=audio_script_count,
                created_at=db_timeline.created_at
            )
        )

    return timeline_list


@router.get(
    "/timeline/{timeline_id}",
    response_model=Timeline,
)
async def get_timeline(
    timeline_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    Get a specific timeline by ID.

    Args:
        timeline_id: UUID of the timeline to retrieve

    Returns:
        Timeline: Complete timeline with all sections

    Raises:
        HTTPException: 404 if timeline not found
    """
    logger.debug(f"Retrieving timeline: {timeline_id}")

    db_timeline = await timeline_service.get_timeline_by_id(db, timeline_id)

    if db_timeline is None:
        logger.warning(
            f"Timeline not found: {timeline_id}",
            extra={"timeline_id": str(timeline_id)}
        )
        raise TimelineNotFoundError(str(timeline_id))

    logger.debug(
        f"Retrieved timeline: {timeline_id}",
        extra={"timeline_id": str(timeline_id)}
    )
    return Timeline.model_validate(db_timeline)


@router.get(
    "/timelines/{timeline_id}/skeleton-snapshot",
)
async def get_timeline_skeleton_snapshot(
    timeline_id: UUID,
    generation_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    Get the skeleton events snapshot used to generate a timeline or specific generation.

    Returns the immutable snapshot of skeleton events that were used when
    this timeline or generation was generated. This allows viewing the exact source material
    even if the original skeleton has been modified or deleted.

    Args:
        timeline_id: Timeline UUID
        generation_id: Optional generation UUID. If provided, returns the skeleton for that specific generation.
                       If not provided, returns the timeline-level skeleton (for initial generations).

    Returns:
        dict: Snapshot data with skeleton events and metadata

    Raises:
        HTTPException: 404 if timeline/generation not found or was not generated from skeleton
    """
    if generation_id:
        # Get skeleton snapshot from specific generation
        logger.debug(f"Retrieving skeleton snapshot for generation {generation_id} in timeline {timeline_id}")

        result = await db.execute(
            select(GenerationDB).where(
                GenerationDB.id == str(generation_id),
                GenerationDB.timeline_id == str(timeline_id)
            )
        )
        generation = result.scalar_one_or_none()

        if not generation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Generation {generation_id} not found in timeline {timeline_id}"
            )

        if not generation.source_skeleton_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="This generation was not generated from a skeleton"
            )

        # Retrieve the actual skeleton using the FK
        skeleton = await skeleton_service.get_skeleton(db, UUID(generation.source_skeleton_id))

        if not skeleton:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Source skeleton {generation.source_skeleton_id} not found"
            )

        # Convert skeleton events to snapshot format
        events_snapshot = [
            {
                "id": str(event.id),
                "event_date": event.event_date.isoformat(),
                "event_year": event.event_year,
                "location": event.location,
                "description": event.description,
                "event_order": event.event_order,
                "is_user_added": event.is_user_added,
                "is_user_modified": event.is_user_modified,
            }
            for event in skeleton.events
        ]

        return {
            "timeline_id": str(timeline_id),
            "generation_id": str(generation.id),
            "skeleton_id": str(skeleton.id),
            "events": events_snapshot,
            "snapshot_created_at": generation.created_at.isoformat() if generation.created_at else None,
        }
    else:
        # Fallback: Get skeleton from first generation (for backward compatibility)
        logger.debug(f"Retrieving skeleton snapshot for timeline: {timeline_id}")

        # Get timeline's first generation
        result = await db.execute(
            select(GenerationDB).where(
                GenerationDB.timeline_id == str(timeline_id),
                GenerationDB.generation_order == 1
            )
        )
        first_generation = result.scalar_one_or_none()

        if not first_generation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Timeline {timeline_id} has no generations"
            )

        if not first_generation.source_skeleton_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="This timeline was not generated from a skeleton"
            )

        # Retrieve the actual skeleton using the FK
        skeleton = await skeleton_service.get_skeleton(db, UUID(first_generation.source_skeleton_id))

        if not skeleton:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Source skeleton {first_generation.source_skeleton_id} not found"
            )

        # Convert skeleton events to snapshot format
        events_snapshot = [
            {
                "id": str(event.id),
                "event_date": event.event_date.isoformat(),
                "event_year": event.event_year,
                "location": event.location,
                "description": event.description,
                "event_order": event.event_order,
                "is_user_added": event.is_user_added,
                "is_user_modified": event.is_user_modified,
            }
            for event in skeleton.events
        ]

        return {
            "timeline_id": str(timeline_id),
            "generation_id": str(first_generation.id),
            "skeleton_id": str(skeleton.id),
            "events": events_snapshot,
            "snapshot_created_at": first_generation.created_at.isoformat() if first_generation.created_at else None,
        }


# ============================================================================
# Timeline Deletion
# ============================================================================


@router.delete(
    "/timeline/{timeline_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_timeline(
    timeline_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    Delete a specific timeline.

    Args:
        timeline_id: UUID of the timeline to delete

    Raises:
        HTTPException: 404 if timeline not found
    """
    logger.info(f"Deleting timeline: {timeline_id}")

    deleted = await timeline_service.delete_timeline(db, timeline_id)

    if not deleted:
        logger.warning(
            f"Timeline not found for deletion: {timeline_id}",
            extra={"timeline_id": str(timeline_id)}
        )
        raise TimelineNotFoundError(str(timeline_id))

    logger.info(
        f"Successfully deleted timeline: {timeline_id}",
        extra={"timeline_id": str(timeline_id)}
    )


@router.delete(
    "/timeline/{timeline_id}/generation/{generation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_generation(
    timeline_id: UUID,
    generation_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    Delete a specific generation from a timeline.

    Args:
        timeline_id: UUID of the timeline containing the generation
        generation_id: UUID of the generation to delete

    Raises:
        HTTPException: 404 if timeline or generation not found
        HTTPException: 400 if trying to delete the last generation
    """
    logger.info(f"Deleting generation {generation_id} from timeline {timeline_id}")

    # Check if timeline exists and has more than one generation
    db_timeline = await timeline_service.get_timeline_by_id(db, timeline_id)

    if not db_timeline:
        logger.warning(
            f"Timeline not found: {timeline_id}",
            extra={"timeline_id": str(timeline_id)}
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Timeline {timeline_id} not found"
        )

    if len(db_timeline.generations) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete the last generation of a timeline"
        )

    deleted = await timeline_service.delete_generation(db, generation_id, timeline_id)

    if not deleted:
        logger.warning(
            f"Generation not found for deletion: {generation_id} in timeline {timeline_id}",
            extra={"timeline_id": str(timeline_id), "generation_id": str(generation_id)}
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Generation {generation_id} not found in timeline {timeline_id}"
        )

    logger.info(
        f"Successfully deleted generation: {generation_id} from timeline: {timeline_id}",
        extra={"timeline_id": str(timeline_id), "generation_id": str(generation_id)}
    )


# ============================================================================
# Timeline Extension
# ============================================================================


@router.post("/extend-timeline", response_model=GenerationJobAccepted, status_code=status.HTTP_202_ACCEPTED)
async def extend_timeline_endpoint(
    request: TimelineExtensionRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return await generation_jobs.submit(db, background, "extend-timeline", request, idempotency_key)
