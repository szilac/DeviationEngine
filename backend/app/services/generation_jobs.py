"""Admission, checkpoints, and in-process execution for generation jobs."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, Header, HTTPException
from pydantic import BaseModel
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import models
from app.agents import workflows
from app.agents.orchestrator import StepCheckpoint, StepStatus, WorkflowContext, WorkflowExecution
from app.agents.skeleton_agent import SkeletonAgentOutput
from app.agents.world_state_extractor_agent import (
    REPORT_SECTIONS, previous_snapshot, try_extract_world_state,
)
from app.database import AsyncSessionLocal
from app.db_models import GenerationDB, GenerationJobDB, TimelineDB
from app.exceptions import (
    ContextRetrievalError, DeviationEngineError, HistoricalContextError,
    NotConnectedError, StaleDraftError, TimelineNotFoundError,
)
from app.logging_config import log_tag
from app.services import context_mode, generation_progress, llm_service, skeleton_service, timeline_service
from app.services import audio_service, character_service, media_service, novella_service, ripple_map_service, script_service
from app.services.draft_approval import require_approval
from app.services.history_service import get_history_service

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
RETRYABLE = ("interrupted", "failed")
FINISHED_STAGES = ("completed", "skipped")
tasks: dict[str, asyncio.Task] = {}

Request = (
    models.TimelineCreationRequest | models.TimelineExtensionRequest |
    models.GenerateFromSkeletonRequest | models.ExtendFromSkeletonRequest
)


@dataclass(frozen=True)
class JobPlan:
    request_type: type[Request]
    agent: models.AgentType
    step: str
    stage: str


@dataclass(frozen=True)
class OperationPlan:
    request_type: type[BaseModel]
    admit: Callable[[AsyncSession, dict], Awaitable[dict]]
    execute: Callable[[AsyncSession, dict, BaseModel], Awaitable[str | dict | None]]
    stage: str = "generate"
    save: Callable[[AsyncSession, dict, BaseModel, dict], Awaitable[tuple[str, Callable[[], None]]]] | None = None


IdempotencyKey = Header(default=None, alias="Idempotency-Key", max_length=200)
PLANS: dict[models.GenerationJobKind, JobPlan | OperationPlan] = {
    "generate-timeline": JobPlan(
        models.TimelineCreationRequest, models.AgentType.HISTORIAN,
        workflows.HISTORIAN_STEP, "historian",
    ),
    "extend-timeline": JobPlan(
        models.TimelineExtensionRequest, models.AgentType.HISTORIAN,
        workflows.EXTENSION_HISTORIAN_STEP, "historian",
    ),
    "generate-skeleton": JobPlan(
        models.TimelineCreationRequest, models.AgentType.SKELETON,
        workflows.SKELETON_STEP, "skeleton",
    ),
    "generate-extension-skeleton": JobPlan(
        models.TimelineExtensionRequest, models.AgentType.SKELETON,
        workflows.EXTENSION_SKELETON_STEP, "skeleton",
    ),
    "generate-from-skeleton": JobPlan(
        models.GenerateFromSkeletonRequest, models.AgentType.SKELETON_HISTORIAN,
        workflows.SKELETON_HISTORIAN_STEP, "skeleton_historian",
    ),
    "extend-from-skeleton": JobPlan(
        models.ExtendFromSkeletonRequest, models.AgentType.SKELETON_HISTORIAN,
        workflows.EXTENSION_SKELETON_HISTORIAN_STEP, "skeleton_historian",
    ),
    "generate-ripple-map": OperationPlan(
        models.RippleMapGenerateRequest, ripple_map_service.admit_create, ripple_map_service.run_create,
    ),
    "extend-ripple-map": OperationPlan(
        models.AddGenerationsRequest, ripple_map_service.admit_extension, ripple_map_service.run_extension,
    ),
    "generate-novella": OperationPlan(
        models.NovellaGenerateRequest, novella_service.admit_create, novella_service.run_create,
    ),
    "continue-novella": OperationPlan(
        models.NovellaContinueRequest, novella_service.admit_continuation, novella_service.run_continuation,
    ),
    "generate-audio": OperationPlan(
        models.AudioGenerationRequest, audio_service.admit_generation, audio_service.synthesize_audio,
        stage="synthesize", save=audio_service.save_generated_audio,
    ),
    "generate-audio-script": OperationPlan(
        models.ScriptGenerationRequest, script_service.admit_generation, script_service.run_generation,
    ),
    "generate-image-prompts": OperationPlan(
        models.ImagePromptSkeletonCreate, media_service.admit_prompt_generation, media_service.run_prompt_generation,
    ),
    "generate-images": OperationPlan(
        models.GenerateImagesRequest, media_service.admit_image_generation, media_service.run_image_generation,
    ),
    "generate-character-profile": OperationPlan(
        models.GenerateProfileRequest, character_service.admit_profile_generation, character_service.run_profile_generation,
    ),
}


async def _find_by_key(db: AsyncSession, key: str | None) -> GenerationJobDB | None:
    if key is not None:
        return await db.scalar(select(GenerationJobDB).where(GenerationJobDB.idempotency_key == key))
    return None


def _reuse(
    job: GenerationJobDB, kind: models.GenerationJobKind, *inputs: dict, target: dict | None = None,
) -> models.GenerationJobAccepted:
    if job.kind != kind or job.request["inputs"] not in inputs or job.request.get("target") != target:
        raise HTTPException(409, "This idempotency key was already used with different inputs")
    return models.GenerationJobAccepted(job_id=job.id)


async def _persist_submission(
    db: AsyncSession, background: BackgroundTasks, kind: models.GenerationJobKind,
    key: str | None, request: dict, stages: list[str], replay_inputs: tuple[dict, ...], metadata: dict,
) -> models.GenerationJobAccepted:
    job_id = str(uuid4())
    statement = insert(GenerationJobDB).values(
        id=job_id, kind=kind, idempotency_key=key, request=request,
        status="queued", stages={name: {"status": "pending"} for name in stages},
        stage_outputs={}, created_at=utcnow(), **metadata,
    )
    inserted = await db.execute(statement.on_conflict_do_nothing(index_elements=["idempotency_key"]))
    if inserted.rowcount == 0:
        job = await _find_by_key(db, key)
        return _reuse(job, kind, *replay_inputs, target=request.get("target"))
    await db.commit()
    background.add_task(start, job_id)
    return models.GenerationJobAccepted(job_id=job_id)


async def submit_operation(
    db: AsyncSession, background: BackgroundTasks, kind: models.GenerationJobKind,
    request: BaseModel, key: str | None, **target: str,
) -> models.GenerationJobAccepted:
    plan = PLANS[kind]
    inputs = request.model_dump(mode="json")
    existing = await _find_by_key(db, key)
    if existing:
        return _reuse(existing, kind, inputs, target=target)
    try:
        metadata = await plan.admit(db, {**target, **inputs})
    except (HTTPException, DeviationEngineError):
        # A concurrent replay can save the resource while admission is checking it.
        existing = await _find_by_key(db, key)
        if existing:
            return _reuse(existing, kind, inputs, target=target)
        raise
    approved_revision = metadata.pop("approved_revision", None)
    stages = [plan.stage, "save"] if plan.save else [plan.stage]
    return await _persist_submission(
        db, background, kind, key,
        {"inputs": inputs, "target": target, "approved_revision": approved_revision},
        stages, (inputs,), metadata,
    )


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def job_error(exc: Exception) -> dict[str, str]:
    if isinstance(exc, DeviationEngineError) and exc.code:
        code = exc.code
    elif isinstance(exc, NotConnectedError):
        code = "not_connected"
    elif isinstance(exc, ContextRetrievalError):
        code = "context_retrieval"
    elif isinstance(exc, HistoricalContextError):
        code = "historical_context"
    else:
        code = "generation_failed"

    if isinstance(exc, DeviationEngineError):
        message = exc.message
    elif isinstance(exc, HTTPException):
        message = str(exc.detail)
    else:
        message = str(exc) or type(exc).__name__
    return {"code": code, "message": message}


async def _load_inputs(
    db: AsyncSession, request: Request,
) -> tuple[models.Timeline | None, models.SkeletonResponse | None]:
    timeline = None
    if isinstance(request, (models.TimelineExtensionRequest, models.ExtendFromSkeletonRequest)):
        row = await timeline_service.get_timeline_by_id(db, request.timeline_id)
        if row is None:
            raise TimelineNotFoundError(str(request.timeline_id))
        timeline = models.Timeline.model_validate(row)

    skeleton = None
    if isinstance(request, (models.GenerateFromSkeletonRequest, models.ExtendFromSkeletonRequest)):
        skeleton = await skeleton_service.get_skeleton(db, request.skeleton_id)
        if skeleton is None:
            raise HTTPException(404, f"Skeleton with ID {request.skeleton_id} not found")
        if isinstance(request, models.GenerateFromSkeletonRequest):
            if skeleton.skeleton_type != models.SkeletonType.TIMELINE_DRAFT:
                raise HTTPException(400, "This endpoint is for timeline draft skeletons only.")
        elif skeleton.parent_timeline_id != request.timeline_id:
            raise HTTPException(400, f"Skeleton {skeleton.id} is not an extension skeleton for this timeline")
        elif skeleton.extension_start_year is None or skeleton.extension_end_year is None:
            raise HTTPException(400, f"Skeleton {skeleton.id} has no extension period")
        require_approval(skeleton.revision, skeleton.approved_revision, request.revision)
        if isinstance(request, models.GenerateFromSkeletonRequest):
            _creation_request(request, skeleton)
    return timeline, skeleton


def _require_extension_parent(
    parent_id: str | None, expected_parent_id: str | None, *, from_draft: bool,
) -> None:
    if parent_id != expected_parent_id:
        raise StaleDraftError(from_draft)


def _extension_parent_id(timeline: models.Timeline) -> str | None:
    parent = timeline.latest_generation
    return str(parent.id) if parent else None


def _require_draft_parent(timeline: models.Timeline, skeleton: models.SkeletonResponse) -> None:
    expected = skeleton.expected_parent_generation_id
    _require_extension_parent(
        _extension_parent_id(timeline), str(expected) if expected else None, from_draft=True,
    )
    if skeleton.extension_start_year != timeline.extension_start_year:
        raise StaleDraftError(from_draft=True)


def _creation_request(
    request: models.GenerateFromSkeletonRequest, skeleton: models.SkeletonResponse,
) -> models.TimelineCreationRequest:
    return models.TimelineCreationRequest(
        deviation_date=skeleton.deviation_date,
        deviation_description=skeleton.deviation_description,
        simulation_years=skeleton.period_years,
        scenario_type=skeleton.scenario_type or models.ScenarioType.LOCAL_DEVIATION,
        narrative_mode=request.narrative_mode,
        narrative_custom_pov=request.narrative_custom_pov,
    )


async def _with_draft_settings(db: AsyncSession, request: Request) -> Request:
    """A draft's report starts from the draft's narrative settings unless the request names a mode."""
    if not isinstance(request, (models.GenerateFromSkeletonRequest, models.ExtendFromSkeletonRequest)):
        return request
    if request.narrative_mode is not None:
        return request
    skeleton = await skeleton_service.get_skeleton(db, request.skeleton_id)
    if skeleton is None:
        return request  # _load_inputs reports the missing draft
    mode = skeleton.narrative_mode or models.NarrativeMode.BASIC
    pov = skeleton.narrative_custom_pov if mode == models.NarrativeMode.ADVANCED_CUSTOM_POV else None
    return request.model_copy(update={"narrative_mode": mode, "narrative_custom_pov": pov})


async def submit(
    db: AsyncSession, background: BackgroundTasks, kind: models.GenerationJobKind,
    request: Request, key: str | None,
) -> models.GenerationJobAccepted:
    sent = request.model_dump(mode="json")  # a replay may repeat the raw body or the resolved one
    request = await _with_draft_settings(db, request)
    inputs = request.model_dump(mode="json")

    existing = await _find_by_key(db, key)
    if existing:
        return _reuse(existing, kind, inputs, sent)

    timeline, skeleton = await _load_inputs(db, request)
    parent_id = _extension_parent_id(timeline) if timeline else None
    if isinstance(request, models.ExtendFromSkeletonRequest):
        _require_draft_parent(timeline, skeleton)
    if kind in ("extend-timeline", "extend-from-skeleton"):
        workflows.extension_narrative_request(timeline, request)
    requested = request.context_mode or (skeleton.context_mode if skeleton else None)
    decision = await context_mode.decide(db, requested)
    if isinstance(request, models.TimelineCreationRequest) and decision.used == "full":
        start_year = request.deviation_date.year
        end_year = start_year + request.simulation_years
        periods = get_history_service().get_available_periods()
        if not any(period["start"] <= end_year and period["end"] >= start_year for period in periods):
            raise HistoricalContextError(
                "No historical context available for the specified date range",
                details={"deviation_date": str(request.deviation_date), "simulation_years": request.simulation_years},
            )
    plan = PLANS[kind]
    await llm_service.validate_model_connection(db, plan.agent)
    advanced = plan.stage != "skeleton" and workflows.uses_storyteller(request.narrative_mode)
    if advanced:
        await llm_service.validate_model_connection(db, models.AgentType.STORYTELLER)

    stages = ["context", plan.stage]
    if advanced:
        stages.append("storyteller")
    stages.append("save")
    if plan.stage != "skeleton":
        stages.extend(("world_state", "indexing"))

    if timeline:
        label = timeline.timeline_name or timeline.root_deviation_description
    elif skeleton:
        label = skeleton.deviation_description
    else:
        label = request.deviation_description

    if timeline:
        current_parent_id = await timeline_service.lock_extension_parent(db, timeline.id)
        existing = await _find_by_key(db, key)
        if existing:
            return _reuse(existing, kind, inputs, sent)
        _require_extension_parent(
            current_parent_id, parent_id, from_draft=kind == "extend-from-skeleton",
        )

    return await _persist_submission(
        db, background, kind, key, {
            "inputs": inputs,
            "approved_revision": skeleton.revision if skeleton else None,
            "context_mode": asdict(decision),
            "expected_parent_generation_id": parent_id,
        }, stages, (inputs, sent), {"label": label, "timeline_id": str(timeline.id) if timeline else None},
    )


async def start(job_id: str) -> None:
    # Called by the response background hook after the 202 body has been sent.
    task = asyncio.create_task(run(job_id), name=f"generation-job-{job_id}")
    tasks[job_id] = task

    def forget(finished: asyncio.Task) -> None:
        if tasks.get(job_id) is finished:
            del tasks[job_id]
        if not finished.cancelled() and finished.exception():
            error = finished.exception()
            logger.error("Generation job %s stopped unexpectedly", job_id, exc_info=error)

    task.add_done_callback(forget)


async def stop_jobs() -> None:
    active = list(tasks.values())
    for task in active:
        task.cancel()
    await asyncio.gather(*active, return_exceptions=True)


async def interrupt_jobs() -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(GenerationJobDB).where(GenerationJobDB.status.in_(ACTIVE)).values(
                status="interrupted", finished_at=utcnow(), revision=GenerationJobDB.revision + 1,
            )
        )
        await db.commit()


async def get(db: AsyncSession, job_id: UUID | str) -> GenerationJobDB:
    job = await db.get(GenerationJobDB, str(job_id))
    if job is None:
        raise HTTPException(404, "Generation job not found")
    return job


async def replay_snapshot(job_id: UUID) -> tuple[int, models.GenerationJob]:
    async with AsyncSessionLocal() as db:
        job = await get(db, job_id)
        return job.revision, models.GenerationJob.model_validate(job)


async def retry(db: AsyncSession, background: BackgroundTasks, job_id: UUID) -> models.GenerationJob:
    job = await get(db, job_id)
    if job.status not in RETRYABLE:
        raise HTTPException(409, "Only failed or interrupted jobs can be retried")

    stages = {
        name: stage if stage["status"] in FINISHED_STAGES else {"status": "pending"}
        for name, stage in job.stages.items()
    }
    updated = await db.execute(
        update(GenerationJobDB).where(
            GenerationJobDB.id == str(job_id), GenerationJobDB.revision == job.revision,
        ).values(
            status="queued", stages=stages, error=None, started_at=None, finished_at=None,
            revision=GenerationJobDB.revision + 1,
        ).returning(GenerationJobDB).execution_options(populate_existing=True)
    )
    job = updated.scalar_one_or_none()
    if job is None:
        raise HTTPException(409, "The job status changed before it could be retried")
    await db.commit()
    snapshot = models.GenerationJob.model_validate(job)
    generation_progress.publish(snapshot, job.revision)
    background.add_task(start, str(job_id))
    return snapshot


class JobExecution:
    def __init__(self, db: AsyncSession, job: GenerationJobDB):
        self.db = db
        self.job = job

    async def commit(self, step: str | None = None) -> None:
        self.job.revision += 1
        await self.db.commit()
        generation_progress.publish(models.GenerationJob.model_validate(self.job), self.job.revision, step)

    def done(self, stage: str) -> bool:
        return self.job.stages.get(stage, {}).get("status") in FINISHED_STAGES

    async def record(
        self, stage: str, status: str, *, output: dict | None = None, error: str | None = None,
    ) -> None:
        state = {**self.job.stages[stage], "status": status}
        if status == "running":
            state["started_at"] = utcnow().isoformat()
        else:
            state["finished_at"] = utcnow().isoformat()
        if error is not None:
            state["error"] = error
        self.job.stages = {**self.job.stages, stage: state}
        if output is not None:
            self.job.stage_outputs = {**self.job.stage_outputs, stage: output}
        await self.commit(stage)

    def workflow_execution(self, plan: JobPlan) -> WorkflowExecution:
        steps = {plan.step: plan.stage}
        if "storyteller" in self.job.stages:
            steps[workflows.STORYTELLER_STEP] = "storyteller"
        checkpoints = {}
        for step, stage in steps.items():
            saved = self.job.stage_outputs.get(stage)
            if saved is not None:
                result = saved["result"]
                state = dict(saved["state"])
                if stage == "skeleton":
                    result = SkeletonAgentOutput.model_validate(result)
                elif stage != "storyteller":
                    result = models.StructuredReport.model_validate(result)
                    state["structured_report"] = result
                checkpoints[step] = StepCheckpoint(result, state)

        # The orchestrator can also encounter a conditional storyteller step that does not
        # belong to this job. Ignore its skip notification.
        async def on_step(step: str, status: StepStatus, ctx: WorkflowContext) -> None:
            stage = steps.get(step)
            if stage is None:
                return
            output = None
            if status == StepStatus.COMPLETED:
                keys = {
                    "skeleton": ("extension_start_year", "model_details"),
                    "storyteller": ("advanced_narrative", "storyteller_details"),
                }.get(stage, ("basic_narrative", "timeline_name", "model_details"))
                output = jsonable_encoder({
                    "result": ctx.get_result(step),
                    "state": {key: ctx.get(key) for key in keys},
                })
            error = ctx.errors.get(step)
            await self.record(stage, status.value, output=output, error=job_error(error)["message"] if error else None)

        async def prepare_step(step: str, ctx: WorkflowContext) -> None:
            if step == workflows.STORYTELLER_STEP:
                model, details = await workflows.resolve_workflow_model(self.db, models.AgentType.STORYTELLER)
                ctx.set("storyteller_model", model)
                ctx.set("storyteller_details", details)
            else:
                model, details = await workflows.resolve_workflow_model(self.db, plan.agent)
                ctx.set(f"{plan.agent.value}_model", model)
                ctx.set("model", model)
                ctx.set("model_details", details)

        start_at = next((step for step, stage in steps.items() if not self.done(stage)), None)
        return WorkflowExecution(start_at, checkpoints, on_step, prepare_step)

    async def retrieve_context(
        self, request: Request, timeline: models.Timeline | None, skeleton: models.SkeletonResponse | None,
    ) -> tuple[str, context_mode.ContextDecision]:
        if not self.done("context"):
            await self.record("context", "running")
            decision = context_mode.ContextDecision(**self.job.request["context_mode"])
            historical, decision = await _retrieve_history(
                self.db, self.job.kind, request, decision, timeline, skeleton,
            )
            prior = previous_snapshot(timeline) if timeline else None
            output = {
                "historical_context": historical,
                "decision": asdict(decision),
                "prior": prior.model_dump(mode="json") if prior else None,
            }
            if timeline:
                output["extension_start_year"] = timeline.extension_start_year
            await self.record("context", "completed", output=output)
        saved = self.job.stage_outputs["context"]
        return saved["historical_context"], context_mode.ContextDecision(**saved["decision"])

    def require_extension_checkpoint_year(
        self, plan: JobPlan, timeline: models.Timeline, *, from_draft: bool,
    ) -> None:
        generated = self.job.stage_outputs.get(plan.stage)
        context = self.job.stage_outputs.get("context")
        if generated is not None:
            start_year = (
                generated["state"]["extension_start_year"] if plan.stage == "skeleton"
                else generated["result"]["start_year"]
            )
        elif context is not None and not from_draft:
            # Older direct extension jobs fetched context from the maximum end year.
            start_year = context.get("extension_start_year", timeline.total_years_simulated)
        else:
            return

        if start_year != timeline.extension_start_year:
            raise StaleDraftError(from_draft)

    async def generate_and_save(self, plan: JobPlan) -> None:
        inputs = self.job.request["inputs"]
        if self.job.request.get("approved_revision") is not None:
            inputs = {**inputs, "revision": self.job.request["approved_revision"]}
        request = plan.request_type.model_validate(inputs)
        timeline, skeleton = await _load_inputs(self.db, request)
        expected_parent_id = self.job.request.get("expected_parent_generation_id")
        from_draft = isinstance(request, models.ExtendFromSkeletonRequest)
        if from_draft:
            _require_draft_parent(timeline, skeleton)
        if timeline:
            _require_extension_parent(
                _extension_parent_id(timeline), expected_parent_id, from_draft=from_draft,
            )
            self.require_extension_checkpoint_year(plan, timeline, from_draft=from_draft)
        prepared = await self.retrieve_context(request, timeline, skeleton)
        result = await _generate(
            self.job.kind, self.db, request, timeline, skeleton, prepared,
            self.workflow_execution(plan),
        )
        await self.record("save", "running")
        if timeline:
            current_parent_id = await timeline_service.lock_extension_parent(self.db, timeline.id)
            _require_extension_parent(current_parent_id, expected_parent_id, from_draft=from_draft)
        if plan.stage == "skeleton":
            draft = await _save_skeleton(
                self.db, request, result, prepared[1],
                expected_parent_id,
            )
            self.job.skeleton_id = str(draft.id)
        else:
            report = await _save_report(self.db, request, result, prepared[1], skeleton)
            if skeleton:
                report.skeleton_snapshot = skeleton_service.serialize_skeleton_snapshot(skeleton)
            self.job.timeline_id = report.timeline_id
            self.job.generation_id = report.id
        # The result and the checkpoint share a transaction. A crash cannot save a
        # report without also recording the ID that Retry should continue from.
        await self.record("save", "completed")

    async def postprocess_report(self, plan: JobPlan) -> None:
        if not self.done("world_state"):
            await self.record("world_state", "running")
            try:
                generation, timeline = await self.saved_report(self.db)
                report = models.StructuredReport.model_validate(
                    self.job.stage_outputs[plan.stage]["result"]
                )
                prior_data = self.job.stage_outputs["context"]["prior"]
                snapshot = await try_extract_world_state(
                    report, timeline.scenario_type, int(timeline.root_deviation_date[:4]),
                    models.WorldStateSnapshot.model_validate(prior_data) if prior_data else None, self.db,
                )
                if snapshot is None:
                    raise RuntimeError("World-state extraction returned no snapshot")
                generation.world_state_snapshot = snapshot
            except Exception as exc:
                await self.optional_failure("world_state", exc)
            else:
                await self.record("world_state", "completed")

        if not self.done("indexing"):
            await self.index_report()

    async def saved_report(self, db: AsyncSession) -> tuple[GenerationDB, TimelineDB]:
        generation = await db.get(GenerationDB, self.job.generation_id)
        if generation is None:
            raise RuntimeError("The saved generation was deleted")
        timeline = await db.get(TimelineDB, self.job.timeline_id)
        return generation, timeline

    async def index_report(self) -> None:
        from app.services.vector_store_service import get_vector_store_service

        try:
            vector_store = get_vector_store_service()
            if not vector_store.enabled:
                await self.record("indexing", "skipped")
                return

            await self.record("indexing", "running")
            async with AsyncSessionLocal() as db:
                generation, timeline = await self.saved_report(db)
                root_year = int(timeline.root_deviation_date[:4])
                indexed = await vector_store.index_generation_background(
                    generation_id=generation.id, timeline_id=generation.timeline_id,
                    report_sections={section: getattr(generation, section) for section in REPORT_SECTIONS},
                    narrative=generation.narrative_prose,
                    year_start=root_year + generation.start_year,
                    year_end=root_year + generation.end_year,
                    db=db,
                )
                if indexed is False:
                    raise RuntimeError("Some report sections could not be indexed")
        except Exception as exc:
            await self.optional_failure("indexing", exc)
        else:
            await self.record("indexing", "completed")

    async def optional_failure(self, stage: str, exc: Exception) -> None:
        logger.warning("Generation job %s: %s failed", self.job.id, stage, exc_info=exc)
        await self.db.rollback()
        await self.db.refresh(self.job)
        await self.record(stage, "failed", error=job_error(exc)["message"])


async def _retrieve_history(
    db: AsyncSession,
    kind: models.GenerationJobKind,
    request: Request,
    decision: context_mode.ContextDecision,
    timeline: models.Timeline | None,
    skeleton: models.SkeletonResponse | None,
) -> tuple[str, context_mode.ContextDecision]:
    if skeleton:
        root = timeline or _creation_request(request, skeleton)
        if timeline:
            deviation_date, description = root.root_deviation_date, root.root_deviation_description
        else:
            deviation_date, description = root.deviation_date, root.deviation_description
        return await workflows.retrieve_skeleton_context(
            db, decision.requested, deviation_description=description,
            scenario_type=root.scenario_type.value, deviation_date=deviation_date,
            skeleton=skeleton, decision=decision,
        )

    history = get_history_service()
    if timeline:
        scenario_type = timeline.scenario_type.value if kind == "generate-extension-skeleton" else timeline.scenario_type
        (historical, _), decision = await context_mode.retrieve(
            decision,
            lambda mode: history.get_context_for_extension_rag(
                timeline_id=str(timeline.id),
                extension_start_year=timeline.root_deviation_date.year + timeline.extension_start_year,
                deviation_description=timeline.root_deviation_description,
                scenario_type=scenario_type,
                context_mode=mode, db=db,
            ),
        )
    else:
        historical, decision = await context_mode.retrieve(
            decision,
            lambda mode: history.get_context_for_deviation(
                deviation_date=request.deviation_date, simulation_years=request.simulation_years,
                deviation_description=request.deviation_description, scenario_type=request.scenario_type.value,
                context_mode=mode, db=db,
            ),
        )
        if not historical:
            raise HistoricalContextError("No historical context available for the specified date range")
    return historical, decision


async def _generate(kind, db, request, timeline, skeleton, prepared, execution):
    historical, _ = prepared
    options = {"db_session": db, "execution": execution}
    if kind == "generate-timeline":
        return await workflows.execute_timeline_generation(request, historical, **options)
    if kind == "extend-timeline":
        return await workflows.execute_timeline_extension(request, timeline, historical, **options)
    if kind == "generate-skeleton":
        return await workflows.execute_skeleton_generation(request, historical, **options)
    if kind == "generate-extension-skeleton":
        return await workflows.execute_extension_skeleton_generation(timeline, request, historical, **options)
    if kind == "generate-from-skeleton":
        return await workflows.execute_report_from_skeleton(
            skeleton, _creation_request(request, skeleton), prepared_context=prepared, **options,
        )
    return await workflows.execute_extension_from_skeleton(
        timeline, skeleton, request, prepared_context=prepared, **options,
    )


async def _save_skeleton(db, request, result, decision, expected_parent_generation_id):
    options = {
        "agent_output": result["skeleton_output"],
        "model_provider": result.get("skeleton_provider"),
        "model_name": result.get("skeleton_model_name"),
        "context_mode": decision.requested,
        "narrative_mode": request.narrative_mode.value,
        "narrative_custom_pov": request.narrative_custom_pov,
    }
    if isinstance(request, models.TimelineExtensionRequest):
        start_year = result["extension_start_year"]
        return await skeleton_service.create_extension_draft_skeleton(
            db, request.timeline_id, start_year, start_year + request.additional_years,
            expected_parent_generation_id=expected_parent_generation_id, **options,
        )
    return await skeleton_service.create_timeline_draft_skeleton(
        db, request.deviation_date, request.deviation_description, request.scenario_type,
        request.simulation_years, **options,
    )


async def _save_report(db, request, result, decision, skeleton):
    sections = result["structured_report"].model_dump(include=set(REPORT_SECTIONS))
    narrative = result["narrative_prose"]
    source_id = skeleton.id if skeleton else None
    model_info = {
        name: result.get(name) for name in (
            "historian_provider", "historian_model_name", "storyteller_provider", "storyteller_model_name",
        )
    }
    if isinstance(request, (models.TimelineExtensionRequest, models.ExtendFromSkeletonRequest)):
        years = skeleton.period_years if skeleton else request.additional_years
        generation = await timeline_service.extend_timeline_with_new_generation(
            db, request.timeline_id, models.TimelineOutput(**sections, narrative_prose=narrative), years,
            narrative_mode=request.narrative_mode, narrative_custom_pov=request.narrative_custom_pov,
            context_decision=decision, source_skeleton_id=source_id, **model_info,
        )
        if generation is None:
            raise TimelineNotFoundError(str(request.timeline_id))
        return generation

    if skeleton:
        request = _creation_request(request, skeleton)
    timeline = models.Timeline(
        root_deviation_date=request.deviation_date,
        root_deviation_description=request.deviation_description,
        scenario_type=request.scenario_type, generations=[],
    )
    generation = models.Generation(
        timeline_id=timeline.id, generation_order=1, generation_type=models.GenerationType.INITIAL,
        start_year=0, end_year=request.simulation_years, period_years=request.simulation_years,
        narrative_mode=request.narrative_mode, narrative_prose=narrative,
        narrative_custom_pov=request.narrative_custom_pov, source_skeleton_id=source_id,
        context_mode_requested=decision.requested, context_mode_used=decision.used,
        context_fallback_reason=decision.fallback_reason, **sections,
    )
    timeline.generations = [generation]
    output = models.TimelineOutput(
        timeline_name=result.get("timeline_name"), narrative_prose=narrative, **sections,
    )
    await timeline_service.create_timeline_with_initial_generation(db, timeline, output, **model_info)
    if source_id:
        await skeleton_service.link_skeleton_to_timeline(db, source_id, timeline.id)
    return await db.get(GenerationDB, str(generation.id))


async def _run_operation(execution: JobExecution, plan: OperationPlan) -> None:
    job = execution.job
    inputs = dict(job.request["inputs"])
    if job.request.get("approved_revision") is not None:
        inputs["revision"] = job.request["approved_revision"]
    request = plan.request_type.model_validate(inputs)
    target = {**job.request["target"], "job_id": job.id}

    if not execution.done(plan.stage):
        await execution.record(plan.stage, "running")
        result = await plan.execute(execution.db, target, request)
        if plan.save:
            await execution.record(plan.stage, "completed", output=result)
        else:
            job.result_id = result
            await execution.record(plan.stage, "completed")

    if plan.save and not execution.done("save"):
        await execution.record("save", "running")
        job.result_id, cleanup = await plan.save(execution.db, target, request, job.stage_outputs[plan.stage])
        await execution.record("save", "completed")
        try:
            cleanup()
        except OSError:
            logger.warning("Could not remove a replaced asset for job %s", job.id, exc_info=True)


async def run(job_id: str) -> None:
    token = log_tag.set(job_id[:4])
    try:
        async with AsyncSessionLocal() as db:
            claimed = await db.execute(
                update(GenerationJobDB).where(
                    GenerationJobDB.id == job_id, GenerationJobDB.status == "queued",
                ).values(
                    status="running", started_at=utcnow(),
                    attempt_count=GenerationJobDB.attempt_count + 1,
                ).returning(GenerationJobDB)
            )
            job = claimed.scalar_one_or_none()
            if job is None:
                return
            execution = JobExecution(db, job)
            await execution.commit()
            logger.info("Started %s job %s (attempt %s)", job.kind, job.id, job.attempt_count)
            plan = PLANS[job.kind]
            try:
                if isinstance(plan, OperationPlan):
                    await _run_operation(execution, plan)
                else:
                    if not execution.done("save"):
                        await execution.generate_and_save(plan)
                    if job.generation_id:
                        await execution.postprocess_report(plan)
            except Exception as exc:
                logger.error("Generation job %s failed", job_id, exc_info=exc)
                await db.rollback()
                await db.refresh(job)
                job.error = job_error(exc)
                job.status = "failed"
                job.finished_at = utcnow()
                stage = next((name for name in job.stages if not execution.done(name)), None)
                if stage and job.stages[stage]["status"] != "failed":
                    await execution.record(stage, "failed", error=job.error["message"])
                else:
                    await execution.commit()
            else:
                job.status = "succeeded"
                job.finished_at = utcnow()
                job.stage_outputs = {}
                await execution.commit()
                logger.info("Completed generation job %s", job_id)
    finally:
        log_tag.reset(token)
