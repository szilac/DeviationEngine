#!/usr/bin/env python3
"""
Compare two parity runs: deterministic checks plus a blind LLM judge, verdict per case.

    cd backend
    python scripts/parity/judge.py parity/baseline parity/<new>          # all modes and cases in both
    python scripts/parity/judge.py parity/baseline parity/baseline       # self-check: expect no flags

A case is FLAGGED when either run is invalid, a deterministic check fails, or the
candidate scores 2 or more below the reference on any criterion. The owner reviews
flagged cases. Output: <candidate>/judge-vs-<reference-name>.json and .md.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import List, Literal

from pydantic import BaseModel, Field

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from run import CASES, DEFAULT_MODEL, DEFAULT_PROXY  # noqa: E402

SECTIONS = ["executive_summary", "political_changes", "conflicts_and_wars", "economic_impacts",
            "social_developments", "technological_shifts", "key_figures", "long_term_implications"]
CRITERIA = ["date_adherence", "event_adherence", "sections", "grounding", "continuity"]
FLAG_DROP = 2


class Score(BaseModel):
    criterion: Literal["date_adherence", "event_adherence", "sections", "grounding", "continuity"]
    run_x: int = Field(ge=1, le=5)
    run_y: int = Field(ge=1, le=5)
    note: str


class JudgeOutput(BaseModel):
    scores: List[Score]
    main_difference: str


# ---------------------------------------------------------------------------
# Loading and deterministic checks
# ---------------------------------------------------------------------------


def expected_periods(case: str, run: dict) -> list:
    c = CASES[case]
    y = c["simulation_years"]
    if case == "extension":
        a = c["additional_years"]
        return [(0, y), (y, y + a), (y + a, y + 2 * a)]
    if case == "skeleton_edited" and run["events"]:
        # The app derives a reviewed report's period from the approved events (SkeletonResponse
        # .period_years: max - min + 1), not from the requested years.
        years = [e["event_year"] for e in run["events"]]
        return [(0, max(years) - min(years) + 1)]
    return [(0, y)]


def load(run_dir: Path, mode: str, case: str) -> dict:
    d = run_dir / mode / case
    if not (d / "meta.json").exists():
        return {"missing": True}
    meta = json.loads((d / "meta.json").read_text())
    api = json.loads((d / "api.json").read_text())
    final = None
    for step in api.values():  # the last response that carries the whole timeline
        body = step.get("body")
        if isinstance(body, dict) and "generations" in body:
            final = body
    events = []
    if "approve" in api and api["approve"].get("body"):
        events = sorted(api["approve"]["body"].get("events", []), key=lambda e: e["event_order"])
    gens = sorted(final["generations"], key=lambda g: g["generation_order"]) if final else []
    return {"meta": meta, "generations": gens, "events": events}


def checks(case: str, run: dict) -> list:
    problems = []
    if run.get("missing"):
        return ["run missing"]
    if not run["meta"]["valid"]:
        return [f"run invalid: {run['meta']['error'] or 'rag fell back to full context'}"]
    periods = [(g["start_year"], g["end_year"]) for g in run["generations"]]
    if periods != expected_periods(case, run):
        problems.append(f"periods {periods} != expected {expected_periods(case, run)}")
    for i, g in enumerate(run["generations"], 1):
        empty = [s for s in SECTIONS if not (g.get(s) or "").strip()]
        if empty:
            problems.append(f"report {i}: empty sections {empty}")
    wants_narrative = CASES[case]["narrative_mode"] != "none"
    for i, g in enumerate(run["generations"], 1):
        if bool((g.get("narrative_prose") or "").strip()) != wants_narrative:
            problems.append(f"report {i}: narrative {'missing' if wants_narrative else 'unexpected'}")
    return problems


# ---------------------------------------------------------------------------
# Judge
# ---------------------------------------------------------------------------


async def judge_case(model, case: str, mode: str, ref: dict, cand: dict) -> dict:
    from pydantic_ai import Agent, ModelRetry
    from app.prompt_templates.template_loader import render_prompt

    # Blind and position-balanced: which run is shown first depends on the case, not on the role.
    swap = int(hashlib.sha256(f"{mode}/{case}".encode()).hexdigest(), 16) % 2 == 1
    x, y = (cand, ref) if swap else (ref, cand)
    agent = Agent(model=model, system_prompt=render_prompt("parity_judge/system.jinja2"),
                  output_type=JudgeOutput, retries=2)

    @agent.output_validator
    def validate(out: JudgeOutput) -> JudgeOutput:
        got = sorted(s.criterion for s in out.scores)
        if got != sorted(CRITERIA):
            raise ModelRetry(f"Give exactly one score per criterion: {CRITERIA}")
        return out

    prompt = render_prompt(
        "parity_judge/user.jinja2", premise=CASES[case], sections=SECTIONS,
        # Each run drafts its own key events, so each is judged against its own approved list.
        runs=[{"label": "X", "generations": x["generations"], "events": x["events"]},
              {"label": "Y", "generations": y["generations"], "events": y["events"]}],
    )
    out = (await agent.run(prompt)).output
    scores = {}
    for s in out.scores:
        r, c = (s.run_y, s.run_x) if swap else (s.run_x, s.run_y)
        scores[s.criterion] = {"reference": r, "candidate": c, "note": s.note}
    return {"scores": scores, "main_difference": out.main_difference}


async def _with_retry(call, attempts: int = 4, wait: float = 60.0):
    """The proxy answers 503 when the model has no capacity; wait and try again."""
    for attempt in range(1, attempts + 1):
        try:
            return await call()
        except Exception as e:
            if attempt == attempts or "503" not in str(e):
                raise
            print(f"  judge model busy (attempt {attempt}/{attempts}), retrying in {wait:.0f}s", flush=True)
            await asyncio.sleep(wait)


async def main_async(args):
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    model = OpenAIChatModel(args.model, provider=OpenAIProvider(base_url=args.proxy, api_key="not-needed"))
    ref_dir, cand_dir = args.reference.resolve(), args.candidate.resolve()
    results = []
    for mode in ("full", "rag"):
        for case in CASES:
            ref, cand = load(ref_dir, mode, case), load(cand_dir, mode, case)
            if ref.get("missing") and cand.get("missing"):
                continue
            entry = {"mode": mode, "case": case,
                     "reference_problems": checks(case, ref), "candidate_problems": checks(case, cand)}
            reasons = [f"reference: {p}" for p in entry["reference_problems"]]
            reasons += [f"candidate: {p}" for p in entry["candidate_problems"]]
            if not reasons:
                try:
                    entry["judge"] = await _with_retry(lambda: judge_case(model, case, mode, ref, cand))
                    for crit, s in entry["judge"]["scores"].items():
                        if s["reference"] - s["candidate"] >= FLAG_DROP:
                            reasons.append(f"{crit}: {s['reference']} -> {s['candidate']} ({s['note']})")
                except Exception as e:
                    reasons.append(f"judge failed: {type(e).__name__}: {e}")
            entry["flagged"] = bool(reasons)
            entry["reasons"] = reasons
            results.append(entry)
            print(f"[{mode}/{case}] {'FLAGGED' if reasons else 'ok'}", flush=True)

    name = ref_dir.name
    (cand_dir / f"judge-vs-{name}.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    lines = [f"# Parity: {cand_dir.name} vs {name}", "", f"Judge model: `{args.model}`", "",
             "| Mode | Case | Verdict | " + " | ".join(CRITERIA) + " |",
             "|---|---|---|" + "---|" * len(CRITERIA)]
    for r in results:
        sc = r.get("judge", {}).get("scores", {})
        cells = [f"{sc[c]['reference']}→{sc[c]['candidate']}" if c in sc else "–" for c in CRITERIA]
        lines.append(f"| {r['mode']} | {r['case']} | {'**FLAGGED**' if r['flagged'] else 'ok'} | "
                     + " | ".join(cells) + " |")
    for r in results:
        if r["flagged"]:
            lines += ["", f"## {r['mode']}/{r['case']}", *[f"- {x}" for x in r["reasons"]]]
    (cand_dir / f"judge-vs-{name}.md").write_text("\n".join(lines) + "\n")
    flagged = sum(r["flagged"] for r in results)
    print(f"{len(results)} cases, {flagged} flagged -> {cand_dir / f'judge-vs-{name}.md'}")
    return 1 if flagged else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("reference", type=Path)
    ap.add_argument("candidate", type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--proxy", default=os.getenv("CLIPROXY_BASE_URL", DEFAULT_PROXY))
    sys.exit(asyncio.run(main_async(ap.parse_args())))


if __name__ == "__main__":
    main()
