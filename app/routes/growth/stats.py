"""Growth tracker stats."""

from datetime import date

from app.routes.growth.dates import relative_day
from app.tracker_models import (
    DailyLog,
    InterviewRecord,
    JobApplication,
    TopicEntry,
)


def _compute_dashboard_stats(plan):
    """Compute all dashboard statistics for a plan."""
    today = date.today()
    days_elapsed = relative_day(plan, today)
    days_completed_count = min(days_elapsed, plan.duration_days)
    if days_completed_count < 0:
        days_completed_count = 0

    # Daily logs
    logs = DailyLog.query.filter_by(plan_id=plan.id).order_by(DailyLog.day_number).all()
    logs_by_day = {log.day_number: log for log in logs}

    # Count days with at least one checkbox done
    active_days = sum(1 for log in logs if any(log.checkboxes.values()))

    # Streaks
    current_streak = 0
    longest_streak = 0
    temp_streak = 0
    for day_num in range(1, min(days_completed_count, plan.duration_days) + 1):
        log = logs_by_day.get(day_num)
        if log and any(log.checkboxes.values()):
            temp_streak += 1
            longest_streak = max(longest_streak, temp_streak)
        else:
            temp_streak = 0
    current_streak = temp_streak

    # Overall completion
    overall_pct = int((active_days / plan.duration_days) * 100) if plan.duration_days else 0

    config = plan.config
    modules = plan.modules

    # Topic progress — driven by the plan's OWN categories (none for a yoga plan)
    topic_progress = []
    if "topics" in modules:
        for cat in config.get("topic_categories", []):
            entries = TopicEntry.query.filter_by(plan_id=plan.id, category=cat["key"]).all()
            solved = sum(e.solved_count for e in entries)
            target = sum(e.target_count for e in entries)
            topic_progress.append(
                {
                    "label": cat.get("label", cat["key"].upper()),
                    "solved": solved,
                    "target": target,
                    "pct": min(100, int((solved / target) * 100)) if target else 0,
                }
            )

    # Job / interview KPIs — only when the plan actually has those sections
    total_jobs = JobApplication.query.filter_by(plan_id=plan.id).count() if "jobs" in modules else 0
    interviews_count = (
        InterviewRecord.query.filter_by(plan_id=plan.id).count() if "interviews" in modules else 0
    )

    # Weekly data (for charts) — span however many weeks the plan runs
    total_weeks = (plan.duration_days + 6) // 7
    weekly_data = []
    for week_num in range(1, total_weeks + 1):
        start_day = (week_num - 1) * 7 + 1
        end_day = min(week_num * 7, plan.duration_days)
        week_active = 0
        for d in range(start_day, end_day + 1):
            log = logs_by_day.get(d)
            if log and any(log.checkboxes.values()):
                week_active += 1
        weekly_data.append(
            {
                "week": week_num,
                "active_days": week_active,
                "total_days": end_day - start_day + 1,
            }
        )

    # Daily metric trend — one line per numeric metric this plan defines
    last_day = min(days_completed_count, plan.duration_days)
    trend_labels = ["D" + str(d) for d in range(1, last_day + 1)]
    trend_series = []
    for m in config.get("daily_metrics", []):
        if m.get("type", "number") != "number":
            continue
        series = []
        for day_num in range(1, last_day + 1):
            log = logs_by_day.get(day_num)
            series.append((log.metrics if log else {}).get(m["key"], 0) or 0)
        trend_series.append({"label": m["label"], "data": series})

    return {
        "days_elapsed": min(days_completed_count, plan.duration_days),
        "active_days": active_days,
        "overall_pct": overall_pct,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "topic_progress": topic_progress,
        "total_jobs": total_jobs,
        "interviews_count": interviews_count,
        "weekly_data": weekly_data,
        "trend_labels": trend_labels,
        "trend_series": trend_series,
    }


def plan_summaries(plans):
    """Fetch checkbox counts for all visible plans in one query."""
    if not plans:
        return {}
    active = {plan.id: 0 for plan in plans}
    for log in DailyLog.query.filter(DailyLog.plan_id.in_(active.keys())):
        if any(log.checkboxes.values()):
            active[log.plan_id] += 1
    today = date.today()
    return {
        plan.id: {
            "days_elapsed": max(0, min(relative_day(plan, today), plan.duration_days)),
            "pct": int(active[plan.id] * 100 / plan.duration_days) if plan.duration_days else 0,
        }
        for plan in plans
    }
