"""Pacing is judged on years elapsed since the deviation, not on the extension's own length."""
import pytest

from app.prompt_templates.template_loader import render_prompt

SHORT = "SHORT TIMEFRAME"


def _historian_extension(scenario_type, total_years, additional_years):
    return render_prompt(
        "historian/user_extension.jinja2",
        original_deviation_description="d",
        original_deviation_date="1917-07-15",
        scenario_type=scenario_type,
        total_simulation_years=total_years,
        original_end_year=1917 + total_years,
        new_end_year=1917 + total_years + additional_years,
        additional_years=additional_years,
    )


@pytest.mark.parametrize("scenario", ["reality_fracture", "geological_shift", "external_intervention", "local_deviation", "global_deviation"])
def test_late_five_year_extension_is_not_short_timeframe(scenario):
    assert SHORT not in _historian_extension(scenario, total_years=10, additional_years=5)


def test_early_extension_is_still_short_timeframe():
    prompt = _historian_extension("reality_fracture", total_years=2, additional_years=3)
    assert f"{SHORT} (5 years since the deviation)" in prompt


def test_skeleton_extension_uses_elapsed_years():
    kwargs = dict(
        original_deviation_description="d", original_deviation_date="1917-07-15",
        scenario_type="local_deviation", extension_years=5,
        original_end_year=1927, new_end_year=1932,
        last_report_context="x", historical_context="",
    )
    assert SHORT not in render_prompt("skeleton/user_extension.jinja2", extension_start_year=10, **kwargs)
    assert SHORT in render_prompt("skeleton/user_extension.jinja2", extension_start_year=0, **kwargs)
