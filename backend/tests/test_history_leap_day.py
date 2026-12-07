"""Full-context retrieval for a deviation on 29 February (the end year is not a leap year)."""

from datetime import date

from app.services.history_service import get_history_service


def test_leap_day_start_returns_context():
    context = get_history_service().get_context_for_deviation_legacy(date(2000, 2, 29), 1)
    assert context  # used to raise ValueError: day is out of range for month (29 Feb 2001)
