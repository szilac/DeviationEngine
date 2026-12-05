"""Read and retry persisted generation jobs and stream their stage changes."""

import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.database import get_db
from app.db_models import GenerationDB, GenerationJobDB, NotebookLMJobDB, SkeletonDB, TimelineDB
from app.models import GenerationJob, GenerationJobStatus
from app.services import generation_jobs, generation_progress

router = APIRouter(prefix="/api/jobs", tags=["generation jobs"])


def _notebooklm_entry(row: NotebookLMJobDB, timeline_id: str | None) -> GenerationJob:
    status = {
        "pending": "queued", "completed": "succeeded", "failed": "failed",
    }.get(row.status, "running")
    return GenerationJob(
        id=row.id, kind="notebooklm", label=f"NotebookLM · {row.nlm_format.replace('_', ' ').title()}",
        status=status, stages={}, timeline_id=timeline_id, generation_id=None, skeleton_id=None,
        notebooklm_phase=row.status, updated_at=row.updated_at,
        error={"code": "notebooklm_failed", "message": row.error_message} if row.error_message else None,
        created_at=row.created_at, started_at=row.started_at,
        finished_at=row.updated_at if status == "failed" else row.completed_at,
        attempt_count=int(row.started_at is not None),
    )


async def _notebooklm_entries(db: AsyncSession) -> list[GenerationJob]:
    rows = (await db.scalars(select(NotebookLMJobDB))).all()
    unassigned = {gid for row in rows if row.timeline_id is None for gid in row.generation_ids}
    timeline_by_generation = {}
    if unassigned:
        timeline_by_generation = dict((await db.execute(
            select(GenerationDB.id, GenerationDB.timeline_id).where(GenerationDB.id.in_(unassigned)),
        )).tuples().all())
    return [
        _notebooklm_entry(row, row.timeline_id or next(
            (timeline_by_generation[gid] for gid in row.generation_ids if gid in timeline_by_generation), None,
        ))
        for row in rows
    ]


@router.get("", response_model=list[GenerationJob])
async def list_jobs(
    status: GenerationJobStatus | None = None,
    include_notebooklm: bool = False,
    db: AsyncSession = Depends(get_db),
):
    query = (
        select(GenerationJobDB)
        .options(defer(GenerationJobDB.request), defer(GenerationJobDB.stage_outputs))
        .order_by(GenerationJobDB.created_at.desc(), GenerationJobDB.id.desc())
    )
    if status is not None:
        query = query.where(GenerationJobDB.status == status)
    if not include_notebooklm:
        return (await db.scalars(query)).all()

    # A standalone draft can be linked to a timeline by a later report job.
    timeline_id = func.coalesce(
        GenerationJobDB.timeline_id, SkeletonDB.timeline_id, SkeletonDB.parent_timeline_id,
        GenerationJobDB.request["inputs"]["timeline_id"].as_string(),
    )
    draft_id = func.coalesce(GenerationJobDB.skeleton_id, GenerationJobDB.request["inputs"]["skeleton_id"].as_string())
    rows = (await db.execute(
        query.outerjoin(SkeletonDB, draft_id == SkeletonDB.id).add_columns(timeline_id),
    )).all()
    jobs = [
        GenerationJob.model_validate(row).model_copy(update={"timeline_id": UUID(timeline) if timeline else None})
        for row, timeline in rows
    ]
    jobs.extend(job for job in await _notebooklm_entries(db) if status is None or job.status == status)
    ids = {str(job.timeline_id) for job in jobs if job.timeline_id}
    if ids:
        timelines = (await db.execute(
            select(TimelineDB.id, TimelineDB.timeline_name, TimelineDB.root_deviation_description)
            .where(TimelineDB.id.in_(ids)),
        )).all()
        names = {timeline: name or premise for timeline, name, premise in timelines}
        for job in jobs:
            job.timeline_name = names.get(str(job.timeline_id))
    return sorted(jobs, key=lambda job: (job.created_at, job.id), reverse=True)


@router.get("/{job_id}", response_model=GenerationJob)
async def get_job(job_id: UUID, db: AsyncSession = Depends(get_db)):
    return await generation_jobs.get(db, job_id)


@router.post("/{job_id}/retry", response_model=GenerationJob, status_code=202)
async def retry_job(job_id: UUID, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    return await generation_jobs.retry(db, background, job_id)


def _event(job: GenerationJob, step: str | None = None) -> str:
    payload = {"job": job.model_dump(mode="json")}
    if step is not None:
        payload.update(step=step, status=job.stages[step].status)
    return f"data: {json.dumps(payload)}\n\n"


@router.get("/{job_id}/events")
async def job_events(job_id: UUID, db: AsyncSession = Depends(get_db, scope="function")):
    await generation_jobs.get(db, job_id)

    async def stream():
        # Subscribe before reading the current snapshot so a commit cannot fall between
        # replay and live delivery. Ignore notifications already covered by replay.
        with generation_progress.subscribe(str(job_id)) as queue:
            revision, job = await generation_jobs.replay_snapshot(job_id)
            yield _event(job)
            while job.status in generation_jobs.ACTIVE:
                try:
                    change, updated, step = await asyncio.wait_for(queue.get(), 15)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if change <= revision:
                    continue
                revision, job = change, updated
                yield _event(job, step)

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
