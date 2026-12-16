"""Growth tracker plans."""

from datetime import date, timedelta

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.output_safety import local_path
from app.routes.growth import tracker_bp
from app.routes.growth.access import _get_plan_or_404
from app.routes.growth.stats import _compute_dashboard_stats, plan_summaries
from app.routes.growth.storage import create_growth_plan
from app.tracker_models import (
    DailyLog,
    GrowthPlan,
)

from .dates import parse_start

# PLANS LIST


@tracker_bp.route("/")
@login_required
def plans_list():
    plans = (
        GrowthPlan.query.filter_by(user_id=current_user.id)
        .order_by(GrowthPlan.created_at.desc())
        .all()
    )
    plan_stats = plan_summaries(plans)
    return render_template("tracker/plans_list.html", plans=plans, plan_stats=plan_stats)


# CREATE PLAN


@tracker_bp.route("/create", methods=["GET", "POST"])
@login_required
def create_plan():
    if request.method == "POST":
        template = request.form.get("template", "blank")
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        duration = max(1, min(365, request.form.get("duration", 90, type=int)))
        start_str = request.form.get("start_date", "")

        if not name:
            flash("Plan name is required.", "danger")
            return redirect(url_for("tracker.create_plan"))

        try:
            start = parse_start(start_str) if start_str else date.today()
        except ValueError:
            start = date.today()

        plan = create_growth_plan(current_user.id, name, description, template, duration, start)
        flash(f'Plan "{name}" created successfully!', "success")
        return redirect(url_for("tracker.dashboard", plan_id=plan.id))

    return render_template("tracker/create_plan.html")


# DASHBOARD


@tracker_bp.route("/<int:plan_id>/")
@login_required
def dashboard(plan_id):
    plan = _get_plan_or_404(plan_id)
    stats = _compute_dashboard_stats(plan)
    return render_template("tracker/dashboard.html", plan=plan, stats=stats)


# EDIT PLAN (name / description / duration / start date)


@tracker_bp.route("/<int:plan_id>/edit", methods=["POST"])
@login_required
def edit_plan(plan_id):
    plan = _get_plan_or_404(plan_id)
    fallback = local_path(request.referrer) or url_for("tracker.dashboard", plan_id=plan_id)

    name = request.form.get("name", "").strip()
    if not name:
        flash("Plan name is required.", "danger")
        return redirect(fallback)
    plan.name = name
    plan.description = request.form.get("description", "").strip() or None

    try:
        plan.duration_days = max(1, min(365, int(request.form.get("duration", plan.duration_days))))
    except (ValueError, TypeError):
        pass

    start_str = request.form.get("start_date", "")
    if start_str:
        try:
            new_start = parse_start(start_str)
            if new_start != plan.start_date:
                plan.start_date = new_start
                # Realign stored daily-log dates so they match the new start date
                for log in DailyLog.query.filter_by(plan_id=plan.id).all():
                    log.date = new_start + timedelta(days=log.day_number - 1)
        except ValueError:
            pass

    db.session.commit()
    flash("Plan updated!", "success")
    return redirect(fallback)


# DELETE PLAN


@tracker_bp.route("/<int:plan_id>/delete", methods=["POST"])
@login_required
def delete_plan(plan_id):
    plan = _get_plan_or_404(plan_id)
    db.session.delete(plan)
    db.session.commit()
    flash(f'Plan "{plan.name}" deleted.', "info")
    return redirect(url_for("tracker.plans_list"))
