"""Growth tracker dates."""

from datetime import date, datetime, timedelta


def _today_day_number(plan):
    """Day number (1-based) corresponding to today. Can be <1 or >duration."""
    return relative_day(plan, date.today())


def _is_future_day(plan, day_number):
    """A day is locked if it hasn't arrived yet — you can't log progress early."""
    return day_number > _today_day_number(plan)


def relative_day(plan, when):
    return (when - plan.start_date).days + 1


def planner_date(value):
    """Keep the adjacent months and calendar grid within supported dates."""
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
        if 1 < parsed.year < 9999:
            return parsed
    except (TypeError, ValueError):
        pass
    return date.today()


def adjacent_months(selected):
    first = selected.replace(day=1)
    previous = (first - timedelta(days=1)).replace(day=1)
    following = (first + timedelta(days=31)).replace(day=1)
    return previous, following


def parse_start(value):
    parsed = datetime.strptime(value, "%Y-%m-%d").date()
    if not 1 < parsed.year < 9999:
        raise ValueError("Plan dates need room for adjacent months")
    return parsed
