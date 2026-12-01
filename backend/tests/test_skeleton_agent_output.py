"""Tests for SkeletonEventOutput date extraction from LLM output."""

import pytest

from app.agents.skeleton_agent import SkeletonEventOutput


@pytest.mark.parametrize("raw, expected", [
    ("1914-06-28", "1914-06-28"),
    ("Around 1914-06-28 (approx.)", "1914-06-28"),
    ("0732-10-10", "0732-10-10"),
    ("732-10-10", "0732-10-10"),   # unpadded early-medieval year
    ("45-03-15", "0045-03-15"),
])
def test_event_date_is_extracted_and_zero_padded(raw, expected):
    event = SkeletonEventOutput(event_date=raw, location="Somewhere", description="Something happens.")
    assert event.event_date == expected


def test_event_date_without_date_is_rejected():
    with pytest.raises(ValueError):
        SkeletonEventOutput(event_date="the autumn of that year", location="X", description="Y")
