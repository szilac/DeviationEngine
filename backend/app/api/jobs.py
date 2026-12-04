"""Read and retry persisted generation jobs and stream their stage changes."""

import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.database import get_db
from app.db_models import GenerationJobDB
from app.models import GenerationJob, GenerationJobStatus
from app.services import generation_jobs, generation_progress

router = APIRouter(prefix="/api/jobs", tags=["generation jobs"])


@router.get("", response_model=list[GenerationJob])
async def list_jobs(status: GenerationJobStatus | None = None, db: AsyncSession = Depends(get_db)):
    query = (
        select(GenerationJobDB)
        .options(defer(GenerationJobDB.request), defer(GenerationJobDB.stage_outputs))
        .order_by(GenerationJobDB.created_at.desc(), GenerationJobDB.id.desc())
    )
    if status is not None:
        query = query.where(GenerationJobDB.status == status)
    return (await db.scalars(query)).all()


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
