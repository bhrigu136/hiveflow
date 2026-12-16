from datetime import date
from types import SimpleNamespace

import pytest

from app.routes.growth.calendar_grid import calendar_grid, topics_for_week
from app.routes.growth.dates import adjacent_months, planner_date, relative_day


@pytest.mark.unit
def test_calendar_boundaries_and_inclusive_duration():
    plan = SimpleNamespace(start_date=date(2024, 2, 28), duration_days=2)
    selected = date(2024, 2, 29)
    grid = calendar_grid(plan, selected, date(2024, 3, 5), {}, {})
    days = {day["date"]: day for week in grid for day in week}
    assert days[selected]["is_selected"] and days[selected]["status"] == "missed"
    assert days[date(2024, 3, 1)]["status"] == "none"
    assert relative_day(plan, selected) == 2
    assert relative_day(plan, date(2024, 2, 27)) == 0
    assert adjacent_months(date(2025, 1, 31)) == (date(2024, 12, 1), date(2025, 2, 1))
    assert adjacent_months(date(2024, 12, 31))[1] == date(2025, 1, 1)
    for invalid in ("2023-02-29", "9999-12-31", "0001-01-01", ""):
        assert planner_date(invalid) == date.today()


@pytest.mark.unit
def test_week_ranges_use_numbers_not_substrings():
    entries = [
        {"weeks": "Week 10", "topics": ["Review"]},
        {"weeks": "1–3", "topics": ["Arrays"]},
        {"weeks": "5-7", "topics": ["Graph"]},
    ]
    assert topics_for_week(entries, 1) == ["Arrays"]
    assert topics_for_week(entries, 2) == ["Arrays"]
    assert topics_for_week(entries, 6) == ["Graph"]
    assert topics_for_week(entries, 10) == ["Review"]
