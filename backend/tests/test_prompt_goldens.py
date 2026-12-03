"""
Prompt goldens: what every agent sends to the model, compared byte-for-byte.

Each case runs an agent's real entry point against a FunctionModel that records
the request (instructions, system and user prompt parts, history) and the
output/function tool schemas, then aborts before any LLM call. The record is
compared with tests/goldens/<case>.txt.

    pytest tests/test_prompt_goldens.py                   # check
    pytest tests/test_prompt_goldens.py --update-goldens  # rewrite after an intended change

A golden diff is reviewed in the commit like code. Inputs: tests/goldens/inputs/.
"""

import json
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agents import (
    character_profiler_agent,
    historian_agent,
    illustrator_agent,
    impersonator_agent,
    ripple_analyst_agent,
    script_writer_agent,
    skeleton_agent,
    skeleton_historian_agent,
    storyteller_agent,
    translator_agent,
    world_state_extractor_agent,
)
from app.models import (
    CausalEdge,
    CausalNode,
    Generation,
    GenerationType,
    NarrativeMode,
    ScenarioType,
    StructuredReport,
    Timeline,
    TimelineCreationRequest,
    TimelineExtensionRequest,
    WorldStateSnapshot,
)
from app.prompt_templates.template_loader import get_template_loader

GOLDENS = Path(__file__).parent / "goldens"
FX = json.loads((GOLDENS / "inputs" / "fixture.json").read_text())
TEMPLATE_DIR = Path(get_template_loader().template_dir)

DEV_DATE = date.fromisoformat(FX["deviation_date"])
DEV_DESC = FX["deviation_description"]
YEARS = FX["simulation_years"]
CONTEXT = FX["historical_context"]
REPORT = FX["report"]
TIMELINE_ID = UUID("00000000-0000-4000-8000-000000000001")


# ---------------------------------------------------------------------------
# Capture
# ---------------------------------------------------------------------------


class _Captured(Exception):
    """Raised by the capturing model to stop the run after the first request."""


def _format_request(messages, info: AgentInfo) -> str:
    out = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            if msg.instructions:
                out.append(f"### instructions\n{msg.instructions}")
            for part in msg.parts:
                content = part.content if isinstance(part.content, str) else repr(part.content)
                out.append(f"### request.{part.part_kind}\n{content}")
        elif isinstance(msg, ModelResponse):
            for part in msg.parts:
                out.append(f"### response.{part.part_kind}\n{getattr(part, 'content', '')}")
    tools = {
        "allow_text_output": info.allow_text_output,
        "output_tools": [
            {"name": t.name, "description": t.description, "parameters": t.parameters_json_schema}
            for t in info.output_tools
        ],
        "function_tools": [
            {"name": t.name, "description": t.description, "parameters": t.parameters_json_schema}
            for t in info.function_tools
        ],
    }
    out.append("### tools\n" + json.dumps(tools, indent=2, sort_keys=True, ensure_ascii=False))
    return "\n\n".join(out) + "\n"


async def _capture(call) -> str:
    seen = {}

    def respond(messages, info):
        if "text" not in seen:  # first request only (retries would add more)
            seen["text"] = _format_request(messages, info)
        raise _Captured

    try:
        await call(FunctionModel(respond))
    except Exception:  # agents wrap errors (AIGenerationError etc.)
        pass
    assert "text" in seen, "agent made no model request"
    return seen["text"]


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def _request(scenario=ScenarioType.LOCAL_DEVIATION, mode=NarrativeMode.BASIC, years=YEARS, pov=None):
    return TimelineCreationRequest(
        deviation_date=DEV_DATE,
        deviation_description=DEV_DESC,
        simulation_years=years,
        scenario_type=scenario,
        narrative_mode=mode,
        narrative_custom_pov=pov,
    )


def _structured_report(start=0, end=YEARS, order=1):
    return StructuredReport(start_year=start, end_year=end, period_years=end - start, report_order=order, **REPORT)


def _timeline(with_world_state=True):
    gen = Generation(
        id=UUID("00000000-0000-4000-8000-000000000002"),
        timeline_id=TIMELINE_ID,
        generation_order=1,
        generation_type=GenerationType.INITIAL,
        start_year=0,
        end_year=YEARS,
        period_years=YEARS,
        narrative_prose=FX["narrative_prose"],
        world_state_snapshot=WorldStateSnapshot(**FX["world_state"]) if with_world_state else None,
        **REPORT,
    )
    return Timeline(
        id=TIMELINE_ID,
        root_deviation_date=DEV_DATE,
        root_deviation_description=DEV_DESC,
        scenario_type=ScenarioType.LOCAL_DEVIATION,
        timeline_name="The Left Turn",
        generations=[gen],
    )


def _extension_request(mode=NarrativeMode.BASIC):
    return TimelineExtensionRequest(
        timeline_id=TIMELINE_ID,
        additional_years=10,
        additional_context=FX["additional_context"],
        narrative_mode=mode,
    )


def _skeleton_events():
    return [skeleton_historian_agent.SkeletonEventInput(**e) for e in FX["skeleton_events"]]


def _generation_dict():
    return {"start_year": 0, "end_year": YEARS, "narrative_prose": FX["narrative_prose"], **REPORT}


def _report_text():
    return "\n\n".join(f"{k}: {v}" for k, v in REPORT.items())


# ---------------------------------------------------------------------------
# Cases: name -> async callable(model)
# ---------------------------------------------------------------------------

CASES = {}

for _s in ScenarioType:
    CASES[f"historian_generate__{_s.value}"] = (
        lambda m, s=_s: historian_agent.generate_timeline(_request(scenario=s), CONTEXT, model=m)
    )
    CASES[f"skeleton_generate__{_s.value}"] = (
        lambda m, s=_s: skeleton_agent.generate_skeleton(DEV_DATE, DEV_DESC, s.value, YEARS, CONTEXT, model=m)
    )
    CASES[f"skeleton_historian_generate__{_s.value}"] = (
        lambda m, s=_s: skeleton_historian_agent.generate_report_from_skeleton(
            DEV_DATE, DEV_DESC, s.value, 0, YEARS, _skeleton_events(), model=m, historical_context=CONTEXT
        )
    )

for _mode in NarrativeMode:
    CASES[f"historian_generate__narrative_{_mode.value}"] = (
        lambda m, mode=_mode: historian_agent.generate_timeline(
            _request(mode=mode, pov=FX["custom_pov"] if mode == NarrativeMode.ADVANCED_CUSTOM_POV else None),
            CONTEXT,
            model=m,
        )
    )

for _years in (1, 5, 50):
    CASES[f"historian_generate__years_{_years}"] = (
        lambda m, y=_years: historian_agent.generate_timeline(_request(years=y), CONTEXT, model=m)
    )

CASES.update({
    "historian_extend": lambda m: historian_agent.extend_timeline(
        _timeline(), _extension_request(), CONTEXT, model=m, previous_world_state=FX["previous_world_state"]
    ),
    "historian_extend__no_world_state": lambda m: historian_agent.extend_timeline(
        _timeline(with_world_state=False), _extension_request(NarrativeMode.NONE), CONTEXT, model=m
    ),
    "skeleton_extend": lambda m: skeleton_agent.generate_skeleton(
        DEV_DATE, DEV_DESC, ScenarioType.LOCAL_DEVIATION.value, 10, CONTEXT, model=m,
        is_extension=True, extension_start_year=YEARS, last_report_context=_report_text(),
    ),
    "skeleton_historian_generate__with_narrative": lambda m: skeleton_historian_agent.generate_report_from_skeleton(
        DEV_DATE, DEV_DESC, ScenarioType.LOCAL_DEVIATION.value, 0, YEARS, _skeleton_events(), model=m,
        historical_context=CONTEXT, include_narrative=True,
    ),
    "skeleton_historian_extend": lambda m: skeleton_historian_agent.generate_report_from_skeleton(
        DEV_DATE, DEV_DESC, ScenarioType.LOCAL_DEVIATION.value, YEARS, YEARS + 10, _skeleton_events(), model=m,
        historical_context=CONTEXT, is_extension=True, last_report_summary=REPORT["executive_summary"],
    ),
    "storyteller_omniscient": lambda m: storyteller_agent.generate_narrative(
        _structured_report(), _request(mode=NarrativeMode.ADVANCED_OMNISCIENT), model=m
    ),
    "storyteller_custom_pov": lambda m: storyteller_agent.generate_narrative(
        _structured_report(), _request(mode=NarrativeMode.ADVANCED_CUSTOM_POV, pov=FX["custom_pov"]),
        custom_pov=FX["custom_pov"], model=m,
    ),
    "storyteller_novella": lambda m: storyteller_agent.generate_novella_prose(
        [_generation_dict()], str(DEV_DATE), DEV_DESC, ScenarioType.LOCAL_DEVIATION.value,
        focus_instructions=FX["novella"]["focus_instructions"], model=m,
    ),
    "storyteller_novella__sequel": lambda m: storyteller_agent.generate_novella_prose(
        [_generation_dict()], str(DEV_DATE), DEV_DESC, ScenarioType.LOCAL_DEVIATION.value,
        previous_novella_title=FX["novella"]["previous_title"],
        previous_novella_content=FX["novella"]["previous_content"], series_order=2, model=m,
    ),
    "illustrator": lambda m: illustrator_agent.generate_image_prompts(
        str(DEV_DATE), DEV_DESC, YEARS, REPORT, FX["narrative_prose"], 3, m,
        focus_areas=["political", "technological"], report_start_year=0,
    ),
    "impersonator": lambda m: impersonator_agent.generate_response(
        FX["character"]["name"], FX["character"]["title"], FX["character"]["short_bio"],
        FX["character"]["role_summary"], FX["character"]["profile_chunks"], FX["character"]["year_context"],
        FX["character"]["user_message"], context_chunks=FX["character"]["context_chunks"], model=m,
    ),
    "character_profiler": lambda m: character_profiler_agent.generate_character_profile(
        FX["character"]["name"], FX["character"]["title"], FX["character"]["era"], _report_text(),
        str(DEV_DATE), DEV_DESC, ScenarioType.LOCAL_DEVIATION.value, model=m,
    ),
    "character_profiler__existing_bio": lambda m: character_profiler_agent.generate_character_profile(
        FX["character"]["name"], FX["character"]["title"], FX["character"]["era"], _report_text(),
        str(DEV_DATE), DEV_DESC, ScenarioType.LOCAL_DEVIATION.value,
        existing_biography=FX["character"]["short_bio"], model=m,
    ),
    "ripple_generate": lambda m: ripple_analyst_agent.generate_ripple_map(
        _report_text(), str(DEV_DATE), DEV_DESC, ScenarioType.LOCAL_DEVIATION.value, "gen-1", model=m
    ),
    "ripple_add_generations": lambda m: ripple_analyst_agent.add_generations_to_ripple_map(
        [CausalNode(**n) for n in FX["ripple"]["nodes"]], [CausalEdge(**e) for e in FX["ripple"]["edges"]],
        _report_text(), str(DEV_DATE), DEV_DESC, ScenarioType.LOCAL_DEVIATION.value, "gen-2", model=m,
    ),
    "translator__generic": lambda m: translator_agent.translate_with_llm(FX["translation_text"], "hu", model=m),
    "translator__podcast_script": lambda m: translator_agent.translate_with_llm(
        FX["translation_text"], "de", content_type=translator_agent.ContentType.PODCAST_SCRIPT, model=m
    ),
    "world_state_extract": lambda m: world_state_extractor_agent.extract_world_state(
        REPORT, ScenarioType.LOCAL_DEVIATION.value, 1914, 1934, None, m
    ),
    "world_state_extract__with_prior": lambda m: world_state_extractor_agent.extract_world_state(
        REPORT, ScenarioType.LOCAL_DEVIATION.value, 1934, 1944, WorldStateSnapshot(**FX["world_state"]), m
    ),
})

for _p in FX["script_presets"]:
    CASES[f"script_writer__{Path(_p['prompt_template_name']).stem}"] = (
        lambda m, p=_p: script_writer_agent.generate_script(
            [_generation_dict()], p, FX["script_custom_instructions"], m
        )
    )

# Templates the app never renders, with the reason. Anything else must have a case.
NOT_COVERED = {
    "illustrator/user_prompts.jinja2": "dead: construct_illustrator_prompt builds its prompt inline",
    "world_state_judge/system.jinja2": "eval script only (scripts/eval_world_state.py)",
    "world_state_judge/user.jinja2": "eval script only (scripts/eval_world_state.py)",
    "parity_judge/system.jinja2": "parity script only (scripts/parity/judge.py)",
    "parity_judge/user.jinja2": "parity script only (scripts/parity/judge.py)",
}

# Pure renderers (no agent run).
PURE_CASES = {
    "world_state_constraints": lambda: world_state_extractor_agent.render_world_state_constraints(
        WorldStateSnapshot(**FX["world_state"])
    ),
}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

_used_templates: set = set()
_ran: set = set()


@pytest.fixture(autouse=True)
def _record_templates(monkeypatch):
    monkeypatch.delenv("DEBUG_AGENT_PROMPTS", raising=False)
    env = get_template_loader().env
    original = env.get_template

    def recording(name, *args, **kwargs):
        _used_templates.add(str(name))
        return original(name, *args, **kwargs)

    monkeypatch.setattr(env, "get_template", recording)


def _check(name: str, text: str, update: bool):
    path = GOLDENS / f"{name}.txt"
    if update:
        path.write_text(text)
        return
    assert path.exists(), f"missing golden {path.name}: run with --update-goldens"
    assert text == path.read_text(), f"{path.name} differs: review the change, then --update-goldens"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(CASES))
async def test_agent_prompt_golden(name, request):
    text = await _capture(CASES[name])
    _check(name, text, request.config.getoption("--update-goldens"))
    _ran.add(name)


@pytest.mark.parametrize("name", sorted(PURE_CASES))
def test_pure_prompt_golden(name, request):
    _check(name, PURE_CASES[name](), request.config.getoption("--update-goldens"))
    _ran.add(name)


def test_goldens_cover_every_template(request):
    """Runs last in this file: every template is rendered by some case, and no golden is orphaned."""
    if _ran != set(CASES) | set(PURE_CASES):
        pytest.skip("only meaningful when the whole golden suite runs")
    templates = {
        str(p.relative_to(TEMPLATE_DIR)) for p in TEMPLATE_DIR.rglob("*.jinja2")
    }
    assert templates - _used_templates - set(NOT_COVERED) == set(), "templates without a golden case"
    assert set(NOT_COVERED) & _used_templates == set(), "NOT_COVERED template is now rendered: add a case"
    if not request.config.getoption("--update-goldens"):
        orphans = {p.stem for p in GOLDENS.glob("*.txt")} - set(CASES) - set(PURE_CASES)
        assert orphans == set(), f"golden files without a case: {sorted(orphans)}"
