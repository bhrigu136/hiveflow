"""Plan creation and daily log persistence."""

from datetime import timedelta
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.routes.growth.dates import relative_day
from app.routes.growth.defaults import (
    CAREER_90DAY_DAILY_CHECKBOXES,
    CAREER_90DAY_DAILY_METRICS,
    CAREER_90DAY_DS_TOPICS,
    CAREER_90DAY_DSA_TOPICS,
    CAREER_90DAY_GOALS,
    CAREER_90DAY_SKILLS,
    CAREER_90DAY_SQL_TOPICS,
    CAREER_90DAY_WEEKLY_PLAN,
)
from app.tracker_models import (
    DailyLog,
    GrowthPlan,
    SkillRating,
    TopicEntry,
)


def _get_or_create_planner_daily_log(plan, target_date):
    """Safely get or create a DailyLog for a given date in a growth plan.

    Avoids violating `uq_daily_log_plan_day` (plan_id, day_number) by:
    1. Checking if a row already exists for this exact date.
    2. Checking if a row exists for the expected relative day_number.
    3. Allocating an unused day_number if date is outside start_date..duration range
       or if day_number is already occupied.
    4. Automatically extending plan.duration_days if needed.
    """
    # 1. Existing log by date
    log = DailyLog.query.filter_by(plan_id=plan.id, date=target_date).first()
    if log:
        return log

    # 2. Expected relative day number
    rel_day = relative_day(plan, target_date)

    # Check if a log already exists for this day_number
    if rel_day >= 1:
        log_by_day = DailyLog.query.filter_by(plan_id=plan.id, day_number=rel_day).first()
        if log_by_day:
            if log_by_day.date != target_date:
                log_by_day.date = target_date
            return log_by_day

    # 3. Determine a safe, unused day_number
    existing_days = {
        row[0] for row in db.session.query(DailyLog.day_number).filter_by(plan_id=plan.id).all()
    }

    if rel_day >= 1 and rel_day not in existing_days:
        chosen_day = rel_day
    else:
        # Find next positive integer not in existing_days
        max_existing = max(existing_days) if existing_days else 0
        candidate = max(max_existing + 1, plan.duration_days + 1)
        while candidate in existing_days:
            candidate += 1
        chosen_day = candidate

    if chosen_day > plan.duration_days:
        plan.duration_days = chosen_day

    new_log = DailyLog(
        plan_id=plan.id,
        day_number=chosen_day,
        date=target_date,
    )
    db.session.add(new_log)
    try:
        db.session.flush()
        return new_log
    except IntegrityError:
        db.session.rollback()
        # Handle parallel creation or key collision
        fallback = DailyLog.query.filter_by(plan_id=plan.id, date=target_date).first()
        if fallback:
            return fallback
        existing_days = {
            row[0] for row in db.session.query(DailyLog.day_number).filter_by(plan_id=plan.id).all()
        }
        fallback_day = (max(existing_days) if existing_days else 0) + 1
        if fallback_day > plan.duration_days:
            plan.duration_days = fallback_day
        retry_log = DailyLog(
            plan_id=plan.id,
            day_number=fallback_day,
            date=target_date,
        )
        db.session.add(retry_log)
        db.session.flush()
        return retry_log


def create_growth_plan(user_id, name, description, template, duration, start):
    plan = GrowthPlan(
        user_id=user_id,
        name=name,
        description=description or None,
        template_type=template,
        duration_days=duration,
        start_date=start,
    )

    if template == "career_90day":
        plan.duration_days = 90
        plan.config = {
            "modules": ["topics", "jobs", "interviews", "weekly", "skills", "goals"],
            "daily_checkboxes": CAREER_90DAY_DAILY_CHECKBOXES,
            "daily_metrics": CAREER_90DAY_DAILY_METRICS,
            "weekly_plan": CAREER_90DAY_WEEKLY_PLAN,
            "goals": CAREER_90DAY_GOALS,
            "topic_categories": [
                {"key": "dsa", "label": "DSA Tracker", "icon": "code-2"},
                {"key": "sql", "label": "SQL Tracker", "icon": "database"},
                {"key": "datascience", "label": "Data Science", "icon": "brain"},
            ],
        }
    else:
        # Generic plan (e.g. "60 days yoga"): only universal sections —
        # no DSA/SQL/jobs/interviews/skills, which are career-specific.
        plan.config = {
            "modules": ["weekly", "goals"],
            "daily_checkboxes": [
                {"key": "task1", "label": "Task 1 Completed"},
                {"key": "task2", "label": "Task 2 Completed"},
            ],
            "daily_metrics": [
                {"key": "hours", "label": "Hours Worked", "type": "number"},
            ],
            "weekly_plan": [],
            "goals": {
                "primary": "Define your primary goal.",
                "metrics": [],
            },
            "topic_categories": [],
        }

    db.session.add(plan)
    db.session.flush()  # Get plan.id

    # Seed template data
    if template == "career_90day":
        # DSA Topics
        for i, (topic, target) in enumerate(CAREER_90DAY_DSA_TOPICS):
            db.session.add(
                TopicEntry(
                    plan_id=plan.id,
                    category="dsa",
                    topic=topic,
                    target_count=target,
                    solved_count=0,
                    sort_order=i,
                )
            )
        # SQL Topics
        for i, (topic, target) in enumerate(CAREER_90DAY_SQL_TOPICS):
            db.session.add(
                TopicEntry(
                    plan_id=plan.id,
                    category="sql",
                    topic=topic,
                    target_count=target,
                    solved_count=0,
                    sort_order=i,
                )
            )
        # Data Science Topics (target is % completion, stored as solved_count out of 100)
        for i, (topic, target) in enumerate(CAREER_90DAY_DS_TOPICS):
            db.session.add(
                TopicEntry(
                    plan_id=plan.id,
                    category="datascience",
                    topic=topic,
                    target_count=target,
                    solved_count=0,
                    sort_order=i,
                )
            )
        # Skills
        for skill_name in CAREER_90DAY_SKILLS:
            db.session.add(
                SkillRating(
                    plan_id=plan.id,
                    skill_name=skill_name,
                    rating=1,
                )
            )

    db.session.commit()
    return plan


def daily_log(plan, day_number):
    log = DailyLog.query.filter_by(plan_id=plan.id, day_number=day_number).first()
    if not log:
        log = DailyLog(
            plan_id=plan.id,
            day_number=day_number,
            date=plan.start_date + timedelta(days=day_number - 1),
        )
        db.session.add(log)
    return log
