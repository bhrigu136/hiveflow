"""Calendar presentation data without queries or request state."""

import calendar as py_calendar
import re

from .dates import relative_day


def topics_for_week(entries, week):
    topics = []
    for entry in entries:
        ranges = re.findall(
            r"(?<!\d)(\d{1,6})(?:\s*[-–]\s*(\d{1,6}))?(?!\d)", str(entry.get("weeks", ""))
        )
        for first, last in ranges:
            if int(first) <= week <= int(last or first):
                topics.extend(entry.get("topics", []))
                break
    return topics


def calendar_grid(plan, selected_date, today, logs_by_date, logs_by_day):
    year, month = selected_date.year, selected_date.month
    # Build calendar weeks (Monday is first weekday)
    cal = py_calendar.Calendar(firstweekday=0)
    month_calendar = []
    for week in cal.monthdatescalendar(year, month):
        week_days = []
        for d in week:
            log = logs_by_date.get(d)
            if not log:
                d_num = relative_day(plan, d)
                log = logs_by_day.get(d_num)

            # Determine status dot
            status = "none"
            pct = log.completion_pct if log else 0
            has_activity = log is not None and (
                any(log.checkboxes.values()) or len(log.study_tasks) > 0
            )

            if d < today:
                if pct == 100 or (has_activity and pct >= 90):
                    status = "all_done"
                elif pct > 0 or has_activity:
                    status = "partly"
                elif 1 <= relative_day(plan, d) <= plan.duration_days:
                    status = "missed"
            elif d == today:
                if pct == 100:
                    status = "all_done"
                elif pct > 0:
                    status = "partly"
                else:
                    status = "planned"
            else:  # Future
                if pct == 100:
                    status = "all_done"
                elif pct > 0:
                    status = "partly"
                elif 1 <= relative_day(plan, d) <= plan.duration_days:
                    status = "planned"

            week_days.append(
                {
                    "date": d,
                    "day": d.day,
                    "in_month": (d.month == month),
                    "is_today": (d == today),
                    "is_selected": (d == selected_date),
                    "status": status,
                    "log": log,
                }
            )
        month_calendar.append(week_days)

    return month_calendar
