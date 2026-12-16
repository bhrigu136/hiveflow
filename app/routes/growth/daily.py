"""Growth tracker daily."""

import re
from datetime import date, timedelta

from flask import flash, jsonify, redirect, render_template, request, url_for
from flask_login import login_required

from app.extensions import db
from app.routes.growth import tracker_bp
from app.routes.growth.access import _get_plan_or_404
from app.routes.growth.dates import _is_future_day, relative_day
from app.tracker_models import (
    DailyLog,
)

from .storage import daily_log


def _make_key(label, existing_keys):
    """Turn a human label into a stable, unique config key (e.g. 'Morning Yoga' -> 'morning_yoga')."""
    base = re.sub(r"[^a-z0-9]+", "_", (label or "").lower()).strip("_") or "field"
    key, i = base, 2
    while key in existing_keys:
        key = f"{base}_{i}"
        i += 1
    return key


# DAILY TRACKER


@tracker_bp.route("/<int:plan_id>/daily", methods=["GET", "POST"])
@login_required
def daily(plan_id):
    plan = _get_plan_or_404(plan_id)

    if request.method == "POST":
        day_number = request.form.get("day_number", 0, type=int)
        if day_number < 1 or day_number > plan.duration_days:
            flash("Invalid day number.", "danger")
            return redirect(url_for("tracker.daily", plan_id=plan_id))

        if _is_future_day(plan, day_number):
            flash("You can't log a day before it arrives.", "warning")
            return redirect(url_for("tracker.daily", plan_id=plan_id))

        log = daily_log(plan, day_number)

        # Update checkboxes
        config = plan.config
        checkboxes = {}
        for cb in config.get("daily_checkboxes", []):
            key = cb["key"]
            checkboxes[key] = request.form.get(f"cb_{key}") == "on"
        log.checkboxes = checkboxes

        # Update metrics
        metrics = {}
        for m in config.get("daily_metrics", []):
            key = m["key"]
            val = request.form.get(f"metric_{key}", "0")
            try:
                metrics[key] = float(val) if "." in str(val) else int(val)
            except (ValueError, TypeError):
                metrics[key] = 0
        log.metrics = metrics

        # Notes
        log.notes = request.form.get("notes", "").strip() or None

        db.session.commit()
        flash(f"Day {day_number} updated!", "success")
        return redirect(url_for("tracker.daily", plan_id=plan_id))

    # Build all days
    logs = DailyLog.query.filter_by(plan_id=plan.id).order_by(DailyLog.day_number).all()
    logs_map = {log.day_number: log for log in logs}

    today = date.today()
    today_day_number = relative_day(plan, today)

    days = []
    for d in range(1, plan.duration_days + 1):
        day_date = plan.start_date + timedelta(days=d - 1)
        log = logs_map.get(d)
        days.append(
            {
                "number": d,
                "date": day_date,
                "log": log,
                "checkboxes": log.checkboxes if log else {},
                "metrics": log.metrics if log else {},
                "notes": log.notes if log else "",
                "completion_pct": log.completion_pct if log else 0,
                "is_today": d == today_day_number,
                "is_past": d < today_day_number,
                "is_future": d > today_day_number,
            }
        )

    config = plan.config
    return render_template(
        "tracker/daily.html", plan=plan, days=days, config=config, today_day_number=today_day_number
    )


@tracker_bp.route("/<int:plan_id>/daily/<int:day_number>/toggle", methods=["POST"])
@login_required
def toggle_daily(plan_id, day_number):
    plan = _get_plan_or_404(plan_id)
    if day_number < 1 or day_number > plan.duration_days:
        return jsonify({"error": "Invalid day"}), 400

    if _is_future_day(plan, day_number):
        return jsonify({"error": "You can't log a day before it arrives."}), 403

    field = request.form.get("field", "")
    if not field:
        return jsonify({"error": "No field specified"}), 400

    log = daily_log(plan, day_number)

    cb = log.checkboxes
    cb[field] = not cb.get(field, False)
    log.checkboxes = cb
    db.session.commit()

    return jsonify(
        {
            "ok": True,
            "field": field,
            "value": cb[field],
            "completion_pct": log.completion_pct,
        }
    )


@tracker_bp.route("/<int:plan_id>/daily/fields", methods=["POST"])
@login_required
def customize_daily(plan_id):
    """Let the user define their own daily checkboxes & metric columns."""
    plan = _get_plan_or_404(plan_id)
    action = request.form.get("action", "")
    config = plan.config
    checkboxes = config.get("daily_checkboxes", []) or []
    metrics = config.get("daily_metrics", []) or []

    def _keys(items):
        return {it["key"] for it in items}

    if action == "add_checkbox":
        label = request.form.get("label", "").strip()
        if label:
            checkboxes.append({"key": _make_key(label, _keys(checkboxes)), "label": label})

    elif action == "rename_checkbox":
        key, label = request.form.get("key", ""), request.form.get("label", "").strip()
        for cb in checkboxes:
            if cb["key"] == key and label:
                cb["label"] = label

    elif action == "delete_checkbox":
        key = request.form.get("key", "")
        checkboxes = [cb for cb in checkboxes if cb["key"] != key]

    elif action == "add_metric":
        label = request.form.get("label", "").strip()
        if label:
            metrics.append(
                {"key": _make_key(label, _keys(metrics)), "label": label, "type": "number"}
            )

    elif action == "rename_metric":
        key, label = request.form.get("key", ""), request.form.get("label", "").strip()
        for m in metrics:
            if m["key"] == key and label:
                m["label"] = label

    elif action == "delete_metric":
        key = request.form.get("key", "")
        metrics = [m for m in metrics if m["key"] != key]

    config["daily_checkboxes"] = checkboxes
    config["daily_metrics"] = metrics
    plan.config = config
    db.session.commit()
    flash("Daily fields updated!", "success")
    return redirect(url_for("tracker.daily", plan_id=plan_id))
