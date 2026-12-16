"""Growth tracker goals."""

import re
from datetime import date

from flask import flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.extensions import db
from app.routes.growth import tracker_bp
from app.routes.growth.access import _get_plan_or_404, _require_module
from app.tracker_models import (
    InterviewRecord,
    JobApplication,
    SkillRating,
    TopicEntry,
)

# WEEKLY PLANNER


@tracker_bp.route("/<int:plan_id>/weekly", methods=["GET", "POST"])
@login_required
def weekly(plan_id):
    plan = _get_plan_or_404(plan_id)
    redirect_resp = _require_module(plan, "weekly")
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        action = request.form.get("action", "")
        config = plan.config
        week_list = config.get("weekly_plan", []) or []

        def _topics():
            raw = request.form.get("topics", "")
            return [t.strip() for t in raw.replace("\n", ",").split(",") if t.strip()]

        def _idx():
            try:
                return int(request.form.get("index", -1))
            except (ValueError, TypeError):
                return -1

        if action == "add_week":
            label = request.form.get("weeks", "").strip()
            if label:
                week_list.append({"weeks": label, "topics": _topics()})

        elif action == "update_week":
            i = _idx()
            if 0 <= i < len(week_list):
                week_list[i]["weeks"] = (
                    request.form.get("weeks", week_list[i]["weeks"]).strip()
                    or week_list[i]["weeks"]
                )
                week_list[i]["topics"] = _topics()

        elif action == "delete_week":
            i = _idx()
            if 0 <= i < len(week_list):
                week_list.pop(i)

        config["weekly_plan"] = week_list
        plan.config = config
        db.session.commit()
        flash("Weekly roadmap updated!", "success")
        return redirect(url_for("tracker.weekly", plan_id=plan_id))

    config = plan.config
    raw_plan = config.get("weekly_plan", [])

    today = date.today()
    days_elapsed = (today - plan.start_date).days
    current_week = max(1, (days_elapsed // 7) + 1)

    # Enrich each entry with a status, parsing the leading week number safely
    # (custom labels like "Week 1" or "Rest week" must never crash the page).
    weekly_plan = []
    for idx, item in enumerate(raw_plan):
        nums = re.findall(r"(?<!\d)\d{1,6}(?!\d)", str(item.get("weeks", "")))
        status = "upcoming"
        if nums:
            wstart = int(nums[0])
            wend = int(nums[-1])
            if current_week > wend:
                status = "completed"
            elif wstart <= current_week <= wend:
                status = "current"
        weekly_plan.append(
            {
                "index": idx,
                "weeks": item.get("weeks", ""),
                "topics": item.get("topics", []),
                "status": status,
            }
        )

    return render_template(
        "tracker/weekly.html", plan=plan, weekly_plan=weekly_plan, current_week=current_week
    )


# GOALS


@tracker_bp.route("/<int:plan_id>/goals", methods=["GET", "POST"])
@login_required
def goals(plan_id):
    plan = _get_plan_or_404(plan_id)
    redirect_resp = _require_module(plan, "goals")
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        action = request.form.get("action", "")
        config = plan.config
        goals_cfg = config.get("goals", {}) or {}
        metric_list = goals_cfg.get("metrics", []) or []

        def _int(name, default=0):
            try:
                return int(request.form.get(name, default))
            except (ValueError, TypeError):
                return default

        if action == "update_primary":
            goals_cfg["primary"] = (
                request.form.get("primary", "").strip() or "Define your primary goal."
            )

        elif action == "add_metric":
            name = request.form.get("name", "").strip()
            if name:
                metric_list.append(
                    {
                        "name": name,
                        "target": max(1, _int("target", 1)),
                        "current": max(0, _int("current", 0)),
                        "source": "manual",
                    }
                )

        elif action == "update_metric":
            idx = _int("index", -1)
            if 0 <= idx < len(metric_list) and metric_list[idx].get("source", "manual") == "manual":
                metric_list[idx]["name"] = (
                    request.form.get("name", metric_list[idx]["name"]).strip()
                    or metric_list[idx]["name"]
                )
                metric_list[idx]["target"] = max(
                    1, _int("target", metric_list[idx].get("target", 1))
                )
                metric_list[idx]["current"] = max(
                    0, _int("current", metric_list[idx].get("current", 0))
                )

        elif action == "delete_metric":
            idx = _int("index", -1)
            if 0 <= idx < len(metric_list) and metric_list[idx].get("source", "manual") == "manual":
                metric_list.pop(idx)

        goals_cfg["metrics"] = metric_list
        config["goals"] = goals_cfg
        plan.config = config  # reassign — the JSON property only persists on set
        db.session.commit()
        flash("Goals updated!", "success")
        return redirect(url_for("tracker.goals", plan_id=plan_id))

    config = plan.config
    goals_config = config.get("goals", {})

    # Compute live progress for each metric
    metrics = []
    for idx, m in enumerate(goals_config.get("metrics", [])):
        current = 0
        source = m.get("source", "")

        if source == "dsa":
            current = (
                db.session.query(db.func.sum(TopicEntry.solved_count))
                .filter_by(plan_id=plan.id, category="dsa")
                .scalar()
                or 0
            )
        elif source == "sql":
            current = (
                db.session.query(db.func.sum(TopicEntry.solved_count))
                .filter_by(plan_id=plan.id, category="sql")
                .scalar()
                or 0
            )
        elif source == "jobs":
            current = JobApplication.query.filter_by(plan_id=plan.id).count()
        elif source == "interviews":
            current = InterviewRecord.query.filter_by(plan_id=plan.id).count()
        elif source == "ds_project":
            # Count DS topics with 100% completion
            current = (
                TopicEntry.query.filter_by(plan_id=plan.id, category="datascience")
                .filter(TopicEntry.solved_count >= 100)
                .count()
            )
            current = min(current, m.get("target", 1))
        elif source == "skill_nextjs":
            sr = SkillRating.query.filter_by(plan_id=plan.id, skill_name="Next.js").first()
            current = (sr.rating * 10) if sr else 0
        else:
            current = m.get("current", 0)  # Manual goals — user-entered progress

        target = m.get("target", 1)
        pct = min(100, int((current / target) * 100)) if target else 0
        metrics.append(
            {
                "index": idx,
                "name": m["name"],
                "target": target,
                "current": current,
                "pct": pct,
                "editable": source in ("", "manual"),
            }
        )

    return render_template(
        "tracker/goals.html", plan=plan, goals_config=goals_config, metrics=metrics
    )
