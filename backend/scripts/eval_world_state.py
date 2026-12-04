#!/usr/bin/env python3
"""
Ablation eval: does the world-state snapshot improve continuity in timeline extensions?

For each selected timeline, extends it twice from the same state, using the real workflow:
  - arm "snapshot": normal run (structured world state injected into the historian prompt)
  - arm "baseline": render_world_state_constraints patched to return ''
Then a blind LLM judge scores every fact of the prior snapshot against each new report.

Nothing is saved to your timelines: the script works on a copy of data/timelines.db.
Single-step mode never persists the extensions and disables snapshot extraction in both arms.

Chain mode (--chain N) extends each arm N times in a row, saving every step into that arm's
own DB copy so the next step builds on it; the snapshot arm extracts a snapshot after each
step, like the app. Every step is judged against the starting snapshot's facts, with the
changes earlier steps of the same chain explained carried forward. Legacy retrieval mode only.

Usage (from backend/, venv active):
    python scripts/eval_world_state.py [--timeline UUID ...] [--limit 3] [--runs 2]
        [--years 5] [--judge-model claude-sonnet-5-5] [--historian-model M]
        [--extractor-model M] [--chain N] [--out DIR]
    python scripts/eval_world_state.py --rejudge data/eval/world_state_<timestamp>
        (re-score a previous run's stored reports with the current judge prompt; no generation)

Outputs in --out: results.jsonl (one line per extension) and summary.md.
"""

import argparse
import asyncio
import json
import logging
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import List, Literal
from uuid import UUID
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agents import workflows
from app.agents.world_state_extractor_agent import (REPORT_SECTIONS, compact_view, previous_snapshot,
                                                    render_world_state_constraints)
from app.db_models import TimelineDB
from app.models import (AgentLLMConfigRequest, AgentType, LLMProvider, NarrativeMode, Timeline,
                        TimelineExtensionRequest, TimelineOutput)
from app.prompt_templates import render_prompt
from app.services.connections import load_connections, resolve_connection
from app.services import context_mode, llm_service, timeline_service
from app.services.history_service import get_history_service
from app.paths import DATA_DIR, DATABASE_FILE

logger = logging.getLogger("eval_world_state")
LIVE_DB = DATABASE_FILE
ARMS = ("snapshot", "baseline")
VERDICTS = ("preserved", "changed_explained", "contradicted", "not_mentioned")


class FactVerdict(BaseModel):
    fact_id: str
    verdict: Literal["preserved", "changed_explained", "contradicted", "not_mentioned"]
    evidence: str = ""


class JudgeOutput(BaseModel):
    verdicts: List[FactVerdict]


def copy_db(target: Path, source: Path = LIVE_DB) -> Path:
    """Consistent copy of a DB (safe while the app is writing to the live one)."""
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    src.backup(dst)
    src.close()
    dst.close()
    return target


def snapshot_facts(snapshot, latest_text: str) -> list:
    """Number the snapshot's facts; flag whether each already appears in the latest report.

    Facts already in the latest report reach the historian in both arms; the snapshot can
    only make a difference on the others. Name matching is a heuristic.
    """
    text = latest_text.lower()
    facts = []
    for i, e in enumerate(snapshot.entities, 1):
        note = f"; {e.note}" if e.note else ""
        facts.append({"id": f"E{i}", "text": f"{e.name} [{e.type.value}]: {e.status}{note}",
                      "in_latest_report": e.name.lower() in text})
    for i, r in enumerate(snapshot.relations, 1):
        state = "active" if r.active else "inactive"
        facts.append({"id": f"R{i}", "text": f"{r.source} — {r.relation} → {r.target} [{state}]",
                      "in_latest_report": r.source.lower() in text and r.target.lower() in text})
    return facts


async def judge(model, facts, report_sections: dict, as_of_year: int,
                start_year: int, end_year: int) -> dict:
    from pydantic_ai import Agent, ModelRetry

    agent = Agent(model=model, system_prompt=render_prompt("world_state_judge/system.jinja2"),
                  output_type=JudgeOutput, retries=2)
    expected = {f["id"] for f in facts}

    @agent.output_validator
    def validate(out: JudgeOutput) -> JudgeOutput:
        got = [v.fact_id for v in out.verdicts]
        if set(got) != expected or len(got) != len(expected):
            missing = sorted(expected - set(got))
            raise ModelRetry(f"Give exactly one verdict per fact id. Missing: {missing}")
        return out

    prompt = render_prompt(
        "world_state_judge/user.jinja2", facts=facts, as_of_year=as_of_year,
        start_year=start_year, end_year=end_year, report_sections=report_sections,
    )
    result = await agent.run(prompt)
    return {v.fact_id: v.model_dump() for v in result.output.verdicts}


def metrics(facts, verdicts: dict) -> dict:
    out = {}
    for subset, keep in (("all", lambda f: True), ("not_in_latest", lambda f: not f["in_latest_report"])):
        chosen = [f for f in facts if keep(f)]
        counts = {v: sum(verdicts[f["id"]]["verdict"] == v for f in chosen) for v in VERDICTS}
        addressed = len(chosen) - counts["not_mentioned"]
        out[subset] = {"n": len(chosen), **counts,
                       "contradiction_rate": counts["contradicted"] / addressed if addressed else None}
    return out


async def select_timelines(session, ids, limit) -> List[Timeline]:
    if ids:
        rows = [await timeline_service.get_timeline_by_id(session, UUID(i)) for i in ids]
    else:
        result = await session.execute(select(TimelineDB.id))
        rows = [await timeline_service.get_timeline_by_id(session, i) for i in result.scalars()]
    timelines = [Timeline.model_validate(r) for r in rows if r is not None]
    usable = [t for t in timelines if previous_snapshot(t) is not None]
    if not ids:
        # More generations = more accumulated facts the latest report may not repeat.
        usable.sort(key=lambda t: len(t.generations), reverse=True)
        usable = usable[:limit]
    return usable


async def apply_model_overrides(session, args) -> None:
    """Per-agent model overrides, written only into the eval's DB copy."""
    for agent, model in ((AgentType.HISTORIAN, args.historian_model),
                         (AgentType.WORLD_STATE_EXTRACTOR, args.extractor_model)):
        if model:
            await llm_service.set_agent_llm_config(session, AgentLLMConfigRequest(
                agent_type=agent, provider=LLMProvider.CLIPROXY, model_name=model))


async def run_extension(session, timeline, years, context, arm, extract=False) -> dict:
    request = TimelineExtensionRequest(timeline_id=timeline.id, additional_years=years,
                                       narrative_mode=NarrativeMode.NONE)

    async def no_extraction(**kwargs):
        return None

    patches = [] if extract else [patch.object(workflows, "try_extract_world_state", no_extraction)]
    if arm == "baseline":
        patches.append(patch.object(workflows, "render_world_state_constraints", lambda s: ""))
    for p in patches:
        p.start()
    try:
        result = await workflows.execute_timeline_extension(request, timeline, context, db_session=session)
    finally:
        for p in patches:
            p.stop()
    return result


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def fmt(v):
    return "—" if v is None else f"{v:.1%}"


def write_summary(path: Path, records: list, args) -> None:
    ok = [r for r in records if "error" not in r]
    lines = [
        "# World-state ablation results", "",
        f"Run {datetime.now():%Y-%m-%d %H:%M} · {args.runs} run(s) per arm · +{args.years} years · "
        f"judge `{args.judge_model}` · {len(ok)} ok, {len(records) - len(ok)} failed"
        + (f" · rejudge of `{args.rejudge}`" if args.rejudge else ""), "",
        "Contradiction rate = contradicted / facts the report addressed. "
        "\"Not in latest\" = facts the latest report does not name, so only the snapshot "
        "carries them to the historian.", "",
        "## Overall", "",
        "| Arm | Contradiction rate (all) | Contradiction rate (not in latest) | Not mentioned (all) | Extensions |",
        "|---|---|---|---|---|",
    ]
    for arm in ARMS:
        rs = [r for r in ok if r["arm"] == arm]
        lines.append(
            f"| {arm} | {fmt(mean(r['metrics']['all']['contradiction_rate'] for r in rs))} "
            f"| {fmt(mean(r['metrics']['not_in_latest']['contradiction_rate'] for r in rs))} "
            f"| {fmt(mean(r['metrics']['all']['not_mentioned'] / r['metrics']['all']['n'] for r in rs if r['metrics']['all']['n']))} "
            f"| {len(rs)} |"
        )
    lines += ["", "## Per timeline", "",
              "| Timeline | Facts | Arm | Contradicted per run | Contradiction rate (all) |",
              "|---|---|---|---|---|"]
    by_tl = defaultdict(list)
    for r in ok:
        by_tl[(r["timeline_name"], r["n_facts"])].append(r)
    for (name, n), rs in by_tl.items():
        for arm in ARMS:
            arm_rs = [r for r in rs if r["arm"] == arm]
            per_run = ", ".join(str(r["metrics"]["all"]["contradicted"]) for r in arm_rs)
            lines.append(f"| {name} | {n} | {arm} | {per_run} "
                         f"| {fmt(mean(r['metrics']['all']['contradiction_rate'] for r in arm_rs))} |")
    lines += contradiction_lines(ok)
    path.write_text("\n".join(lines) + "\n")


def contradiction_lines(ok: list) -> list:
    found = [(r, v) for r in ok for v in r["verdicts"].values() if v["verdict"] == "contradicted"]
    if not found:
        return []
    lines = ["", "## Contradictions found", ""]
    for r, v in found:
        text = {f["id"]: f["text"] for f in r["facts"]}[v["fact_id"]]
        step = f" · step {r['step']}" if "step" in r else ""
        lines.append(f"- **{r['arm']}** · {r['timeline_name']} · run {r['run']}{step} · "
                     f"{text} — “{v['evidence']}”")
    return lines


def write_chain_summary(path: Path, records: list, args) -> None:
    ok = [r for r in records if "error" not in r]
    lines = [
        "# World-state chain ablation results", "",
        f"Run {datetime.now():%Y-%m-%d %H:%M} · {args.runs} chain(s) per arm per timeline · "
        f"{args.chain} steps of +{args.years} years · historian `{args.historian_model or 'app config'}` · "
        f"extractor `{args.extractor_model or 'app config'}` · judge `{args.judge_model}` · "
        f"{len(ok)} steps ok, {len(records) - len(ok)} failed", "",
        "Every step is judged against the starting snapshot's facts, updated by changes that "
        "earlier steps of the same chain explained. Contradiction rate = contradicted / facts "
        "the report addressed. Snapshot block = size of the world-state block in that step's "
        "historian prompt (0 in the baseline, or after a failed extraction).", "",
        "## By step", "",
        "| Step | Arm | Contradiction rate | Contradicted (mean) | Not mentioned | Snapshot block (chars) "
        "| Extraction prompt (chars) | Extraction s (mean / max) | Chains |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for step in range(1, args.chain + 1):
        for arm in ARMS:
            rs = [r for r in ok if r["step"] == step and r["arm"] == arm]
            if not rs:
                continue
            lines.append(
                f"| {step} | {arm} | {fmt(mean(r['metrics']['all']['contradiction_rate'] for r in rs))} "
                f"| {mean(r['metrics']['all']['contradicted'] for r in rs):.1f} "
                f"| {fmt(mean(r['metrics']['all']['not_mentioned'] / r['n_facts'] for r in rs))} "
                f"| {mean(r['constraint_chars'] for r in rs):,.0f} "
                f"| {extraction_cells(rs)} | {len(rs)} |"
            )
    failed = [r for r in records if "error" in r]
    if failed:
        lines += ["", "## Failed steps (chain stopped there)", ""]
        lines += [f"- {r['arm']} · {r['timeline_name']} · run {r['run']} · step {r['step']}: {r['error'][:200]}"
                  for r in failed]
    lines += contradiction_lines(ok)
    path.write_text("\n".join(lines) + "\n")


def extraction_cells(rs: list) -> str:
    """Prompt size and duration of the step's snapshot extraction ('—' where none ran)."""
    chars = [r["extract_prompt_chars"] for r in rs if r.get("extract_prompt_chars")]
    secs = [r["extract_seconds"] for r in rs if r.get("extract_seconds") is not None]
    size = f"{mean(chars):,.0f}" if chars else "—"
    timing = f"{mean(secs):.0f} / {max(secs):.0f}" if secs else "—"
    return f"{size} | {timing}"


def timed_extraction(measured: dict):
    """Wrap the workflow's extraction to record its prompt size and wall time into `measured`."""
    real = workflows.try_extract_world_state

    async def wrapper(**kwargs):
        report, root, prior = kwargs["structured_report"], kwargs["root_year"], kwargs["prior"]
        measured["extract_prompt_chars"] = len(render_prompt(
            "world_state_extractor/user.jinja2",
            report_sections={k: getattr(report, k) for k in REPORT_SECTIONS},
            scenario_type=kwargs["scenario_type"], start_year=root + report.start_year,
            end_year=root + report.end_year, prior_view=compact_view(prior) if prior else None))
        started = time.monotonic()
        try:
            return await real(**kwargs)
        finally:
            measured["extract_seconds"] = round(time.monotonic() - started, 1)
    return wrapper


async def run_chain(args, out_dir: Path, source_db: Path, timeline, run: int, judge_model, records) -> None:
    """Extend one timeline args.chain times per arm, each arm in its own DB copy."""
    anchor = previous_snapshot(timeline)
    latest = max(timeline.generations, key=lambda g: g.generation_order)
    base_facts = snapshot_facts(anchor, " ".join(getattr(latest, k) for k in REPORT_SECTIONS))
    name = timeline.timeline_name or str(timeline.id)[:8]
    root_year = timeline.root_deviation_date.year
    for arm in (ARMS if run % 2 else ARMS[::-1]):
        db_path = copy_db(out_dir / f"chain_{str(timeline.id)[:8]}_r{run}_{arm}.db", source_db)
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        Session = async_sessionmaker(engine, expire_on_commit=False)
        changes = defaultdict(list)  # fact id -> changes explained earlier in this chain
        try:
            async with Session() as session:
                await apply_model_overrides(session, args)
                for step in range(1, args.chain + 1):
                    current = Timeline.model_validate(
                        await timeline_service.get_timeline_by_id(session, timeline.id))
                    prior = previous_snapshot(current) if arm == "snapshot" else None
                    facts = [{**f, "changes": list(changes[f["id"]])} for f in base_facts]
                    start = root_year + current.total_years_simulated
                    record = {"timeline_id": str(timeline.id), "timeline_name": name, "run": run,
                              "arm": arm, "step": step, "years": args.years, "n_facts": len(facts),
                              "facts": facts, "constraint_chars": len(render_world_state_constraints(prior))}
                    logger.info("%s · chain %d · %s · step %d/%d", name, run, arm, step, args.chain)
                    try:
                        # The last step's snapshot would never be used, so skip that extraction.
                        extract = arm == "snapshot" and step < args.chain
                        measured = {}
                        with patch.object(workflows, "try_extract_world_state", timed_extraction(measured)):
                            result = await run_extension(session, current, args.years, "", arm, extract=extract)
                        sections = {k: getattr(result["structured_report"], k) for k in REPORT_SECTIONS}
                        verdicts = await judge(judge_model, facts, sections, start, start, start + args.years)
                        await timeline_service.extend_timeline_with_new_generation(
                            session, timeline.id, TimelineOutput(**sections), args.years,
                            narrative_mode=NarrativeMode.NONE,
                            historian_provider=result["historian_provider"],
                            historian_model_name=result["historian_model_name"],
                            world_state_snapshot=result["world_state_snapshot"],
                        )
                        await session.commit()
                        record.update(report=sections, verdicts=verdicts, metrics=metrics(facts, verdicts),
                                      historian_model=result["historian_model_name"],
                                      snapshot_extracted=result["world_state_snapshot"] is not None,
                                      **measured)
                        for fid, v in verdicts.items():
                            if v["verdict"] == "changed_explained":
                                changes[fid].append({"step": step, "evidence": v["evidence"]})
                    except Exception as e:
                        logger.exception("Failed: %s chain %d %s step %d", name, run, arm, step)
                        await session.rollback()
                        record["error"] = repr(e)
                    records.append(record)
                    with (out_dir / "results.jsonl").open("a") as f:
                        f.write(json.dumps(record, default=str) + "\n")
                    write_chain_summary(out_dir / "summary.md", records, args)
                    if "error" in record:
                        break  # later steps would build on a missing one
        finally:
            await engine.dispose()


async def make_judge_model(session, model_name: str):
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider
    await load_connections(session)
    connection = resolve_connection("cliproxy")
    return OpenAIChatModel(
        model_name=model_name,
        provider=OpenAIProvider(base_url=connection.base_url, api_key=connection.api_key or "not-needed"),
    )


def judge_period(timeline, years: int):
    """Snapshot cutoff and absolute period of an extension from the timeline's stored state."""
    start = timeline.root_deviation_date.year + timeline.total_years_simulated
    return previous_snapshot(timeline).as_of_year, start, start + years


async def rejudge(args, out_dir: Path) -> None:
    """Re-score the reports stored in a previous run's results.jsonl; no new generation."""
    source = Path(args.rejudge)
    engine = create_async_engine(f"sqlite+aiosqlite:///{source / 'timelines_eval.db'}")
    Session = async_sessionmaker(engine, expire_on_commit=False)
    old = [json.loads(line) for line in (source / "results.jsonl").open()]
    records = []
    async with Session() as session:
        judge_model = await make_judge_model(session, args.judge_model)
        timelines = {}
        for i, record in enumerate(r for r in old if "error" not in r):
            tid = record["timeline_id"]
            if tid not in timelines:
                timelines[tid] = Timeline.model_validate(
                    await timeline_service.get_timeline_by_id(session, UUID(tid)))
            logger.info("Rejudging %s · run %d · %s", record["timeline_name"], record["run"], record["arm"])
            record = {**record, "rejudged_from": str(source)}
            try:
                period = judge_period(timelines[tid], record.get("years", args.years))
                verdicts = await judge(judge_model, record["facts"], record["report"], *period)
                record.update(verdicts=verdicts, metrics=metrics(record["facts"], verdicts))
            except Exception as e:
                logger.exception("Rejudge failed: %s run %d %s", record["timeline_name"], record["run"], record["arm"])
                record.pop("verdicts", None)
                record.pop("metrics", None)
                record["error"] = repr(e)
            records.append(record)
            with (out_dir / "results.jsonl").open("a") as f:
                f.write(json.dumps(record, default=str) + "\n")
            write_summary(out_dir / "summary.md", records, args)
    await engine.dispose()


async def main(args) -> None:
    prefix = ("world_state_rejudge" if args.rejudge else
              "world_state_chain" if args.chain else "world_state")
    out_dir = Path(args.out or DATA_DIR / "eval" /
                   f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}")
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    if args.rejudge:
        await rejudge(args, out_dir)
        print(f"\nDone. Summary: {out_dir / 'summary.md'}\nRaw results: {results_path}")
        return
    db_path = copy_db(out_dir / "timelines_eval.db")
    if args.chain:
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            if (await context_mode.get_configured(session))[0] != "full":
                sys.exit("Chain mode needs the context mode set to Full Context: saved steps would also "
                         "need indexing into the live vector store.")
            judge_model = await make_judge_model(session, args.judge_model)
            timelines = await select_timelines(session, args.timeline, args.limit)
        await engine.dispose()
        if not timelines:
            sys.exit("No timelines with a valid world-state snapshot on their latest generation.")
        logger.info("Chain eval of %d timeline(s); output in %s", len(timelines), out_dir)
        records = []
        for timeline in timelines:
            for run in range(1, args.runs + 1):
                await run_chain(args, out_dir, db_path, timeline, run, judge_model, records)
        print(f"\nDone. Summary: {out_dir / 'summary.md'}\nRaw results: {results_path}")
        return
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    Session = async_sessionmaker(engine, expire_on_commit=False)
    records = []

    async with Session() as session:
        await apply_model_overrides(session, args)
        judge_model = await make_judge_model(session, args.judge_model)
        timelines = await select_timelines(session, args.timeline, args.limit)
        if not timelines:
            sys.exit("No timelines with a valid world-state snapshot on their latest generation.")
        logger.info("Evaluating %d timeline(s); output in %s", len(timelines), out_dir)

        for timeline in timelines:
            snapshot = previous_snapshot(timeline)
            latest = max(timeline.generations, key=lambda g: g.generation_order)
            facts = snapshot_facts(snapshot, " ".join(getattr(latest, k) for k in REPORT_SECTIONS))
            period = judge_period(timeline, args.years)
            root_year = timeline.root_deviation_date.year
            # Same retrieved context for both arms, so only the snapshot differs.
            decision = await context_mode.decide(session)
            (context, _), decision = await context_mode.retrieve(
                decision,
                lambda mode: get_history_service().get_context_for_extension_rag(
                    timeline_id=str(timeline.id),
                    extension_start_year=root_year + timeline.total_years_simulated,
                    deviation_description=timeline.root_deviation_description,
                    scenario_type=timeline.scenario_type, context_mode=mode, db=session,
                ),
            )
            name = timeline.timeline_name or str(timeline.id)[:8]
            for run in range(1, args.runs + 1):
                # Alternate arm order so drift in the provider doesn't favour one arm.
                for arm in (ARMS if run % 2 else ARMS[::-1]):
                    logger.info("%s · run %d · %s", name, run, arm)
                    record = {"timeline_id": str(timeline.id), "timeline_name": name, "run": run,
                              "arm": arm, "n_facts": len(facts), "facts": facts,
                              "generations": len(timeline.generations), "years": args.years}
                    try:
                        report = (await run_extension(session, timeline, args.years, context, arm))["structured_report"]
                        sections = {k: getattr(report, k) for k in REPORT_SECTIONS}
                        verdicts = await judge(judge_model, facts, sections, *period)
                        record.update(report=sections, verdicts=verdicts, metrics=metrics(facts, verdicts))
                    except Exception as e:
                        logger.exception("Failed: %s run %d %s", name, run, arm)
                        record["error"] = repr(e)
                    records.append(record)
                    with results_path.open("a") as f:
                        f.write(json.dumps(record, default=str) + "\n")
                    write_summary(out_dir / "summary.md", records, args)

    await engine.dispose()
    print(f"\nDone. Summary: {out_dir / 'summary.md'}\nRaw results: {results_path}")


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--timeline", action="append", help="Timeline UUID (repeatable). Default: auto-select")
    parser.add_argument("--limit", type=int, default=3, help="Timelines to auto-select (default 3)")
    parser.add_argument("--runs", type=int, default=2, help="Runs per arm (default 2)")
    parser.add_argument("--years", type=int, default=5, help="Years per extension (default 5)")
    parser.add_argument("--judge-model", default="claude-sonnet-5-5", help="CLIProxy model for the judge")
    parser.add_argument("--out", help="Output directory (default data/eval/world_state_<timestamp>)")
    parser.add_argument("--historian-model", help="CLIProxy model for the historian (default: app config)")
    parser.add_argument("--extractor-model", help="CLIProxy model for snapshot extraction (default: app config)")
    parser.add_argument("--chain", type=int, default=0, metavar="N",
                        help="Chain mode: N consecutive extensions per arm (runs = chains per arm)")
    parser.add_argument("--rejudge", metavar="RUN_DIR",
                        help="Re-score the reports of a previous run with the current judge prompt")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(main(parser.parse_args()))
