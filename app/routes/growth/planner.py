"""Growth tracker planner."""

import re
import uuid
from datetime import date, datetime, timedelta

from flask import flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.routes.growth import tracker_bp
from app.routes.growth.access import _get_plan_or_404
from app.routes.growth.calendar_grid import calendar_grid, topics_for_week
from app.routes.growth.dates import adjacent_months, planner_date, relative_day
from app.routes.growth.storage import _get_or_create_planner_daily_log
from app.tracker_models import (
    DailyLog,
    GrowthPlan,
)


@tracker_bp.route("/planner")
@login_required
def active_planner():
    """Shortcut route for the sidebar: jumps to user's active plan's planner."""
    active_plan = (
        GrowthPlan.query.filter_by(user_id=current_user.id, is_active=True)
        .order_by(GrowthPlan.created_at.desc())
        .first()
    )
    if not active_plan:
        active_plan = (
            GrowthPlan.query.filter_by(user_id=current_user.id)
            .order_by(GrowthPlan.created_at.desc())
            .first()
        )
    if active_plan:
        return redirect(url_for("tracker.planner", plan_id=active_plan.id))
    flash("Create a growth or study plan to get started with your planner.", "info")
    return redirect(url_for("tracker.create_plan"))


@tracker_bp.route("/<int:plan_id>/planner")
@login_required
def planner(plan_id):
    """ZenAlpha-inspired Study Planner: Month calendar, daily checklist & reflections."""
    plan = _get_plan_or_404(plan_id)
    today = date.today()

    date_str = request.args.get("date", "").strip()
    selected_date = planner_date(date_str)

    # Month calendar calculation
    month_name = selected_date.strftime("%B %Y")

    prev_month_date, next_month_date = adjacent_months(selected_date)

    # Day number in plan
    selected_day_num = relative_day(plan, selected_date)

    # Load existing logs for this plan
    all_logs = DailyLog.query.filter_by(plan_id=plan.id).all()
    logs_by_date = {l.date: l for l in all_logs if l.date}
    logs_by_day = {l.day_number: l for l in all_logs}

    month_calendar = calendar_grid(plan, selected_date, today, logs_by_date, logs_by_day)

    # Week info (Monday to Sunday of the selected day's week)
    week_start = selected_date - timedelta(days=selected_date.weekday())
    week_end = week_start + timedelta(days=6)
    week_label = f"{week_start.strftime('%d %b')} – {week_end.strftime('%d %b')}"

    week_number = max(1, (selected_day_num - 1) // 7 + 1)
    weekly_topics = topics_for_week(plan.config.get("weekly_plan", []), week_number)

    # Selected day's log
    current_log = logs_by_date.get(selected_date)
    if not current_log and selected_day_num >= 1 and selected_day_num <= plan.duration_days:
        current_log = logs_by_day.get(selected_day_num)

    daily_study_tasks = current_log.study_tasks if current_log else []
    daily_reflection = (
        current_log.reflection if current_log else {"learned": "", "difficult": "", "improve": ""}
    )

    # Combine with predefined habit checkboxes
    daily_checkboxes = plan.config.get("daily_checkboxes", [])
    combined_habits = []
    for cb in daily_checkboxes:
        k = cb["key"]
        is_done = current_log.checkboxes.get(k, False) if current_log else False
        combined_habits.append({"key": k, "label": cb["label"], "checked": is_done})

    # Navigation days
    prev_day = selected_date - timedelta(days=1)
    next_day = selected_date + timedelta(days=1)

    # Exam / Milestone target countdown
    exam_name = plan.config.get("exam_name", "Target Exam / Goal")
    exam_date_str = plan.config.get("exam_date", "")
    days_to_exam = None
    if exam_date_str:
        try:
            exam_dt = datetime.strptime(exam_date_str, "%Y-%m-%d").date()
            days_to_exam = (exam_dt - today).days
        except ValueError:
            pass

    return render_template(
        "tracker/planner.html",
        plan=plan,
        selected_date=selected_date,
        selected_day_num=selected_day_num,
        today=today,
        is_today=(selected_date == today),
        prev_day=prev_day,
        next_day=next_day,
        month_name=month_name,
        prev_month_date=prev_month_date,
        next_month_date=next_month_date,
        month_calendar=month_calendar,
        week_label=week_label,
        weekly_topics=weekly_topics,
        current_log=current_log,
        daily_study_tasks=daily_study_tasks,
        daily_reflection=daily_reflection,
        combined_habits=combined_habits,
        exam_name=exam_name,
        exam_date_str=exam_date_str,
        days_to_exam=days_to_exam,
        zen_alpha_tests=plan.config.get("zen_alpha_tests", []),
        available_subjects=(
            [
                "Digital Logic",
                "Database Management Systems (DBMS)",
                "Computer Organization & Architecture (COA)",
                "Operating Systems",
                "Algorithms",
                "C Programming",
                "Data Structures",
                "Computer Networks",
                "Discrete Mathematics",
                "Theory of Computation (TOC)",
                "Compiler Design",
                "Engineering Mathematics",
                "General Aptitude",
            ]
            + [
                cs.strip()
                for cs in plan.config.get("custom_subjects", [])
                if isinstance(cs, str)
                and cs.strip()
                and cs.strip()
                not in [
                    "Digital Logic",
                    "Database Management Systems (DBMS)",
                    "Computer Organization & Architecture (COA)",
                    "Operating Systems",
                    "Algorithms",
                    "C Programming",
                    "Data Structures",
                    "Computer Networks",
                    "Discrete Mathematics",
                    "Theory of Computation (TOC)",
                    "Compiler Design",
                    "Engineering Mathematics",
                    "General Aptitude",
                ]
            ]
        ),
    )


@tracker_bp.route("/<int:plan_id>/planner/task/add", methods=["POST"])
@login_required
def planner_add_task(plan_id):
    """Add a study task to a specific day in the planner."""
    plan = _get_plan_or_404(plan_id)
    date_str = request.form.get("date", "").strip()
    title = request.form.get("title", "").strip()
    category = request.form.get("category", "Study").strip() or "Study"
    other_cat = request.form.get("other_category", "").strip()
    if (category in ("Other", "Custom", "") or not category) and other_cat:
        category = other_cat
    elif other_cat and category == "Other":
        category = other_cat

    # If the user added a new custom subject (like "Networking"), auto-persist to plan config
    default_subjects_set = {
        "Digital Logic",
        "Database Management Systems (DBMS)",
        "Computer Organization & Architecture (COA)",
        "Operating Systems",
        "Algorithms",
        "C Programming",
        "Data Structures",
        "Computer Networks",
        "Discrete Mathematics",
        "Theory of Computation (TOC)",
        "Compiler Design",
        "Engineering Mathematics",
        "General Aptitude",
        "Study",
        "Other",
    }
    if category and category not in default_subjects_set:
        existing_custom = plan.config.get("custom_subjects", [])
        if not isinstance(existing_custom, list):
            existing_custom = []
        if category not in existing_custom:
            new_cfg = dict(plan.config)
            new_cfg["custom_subjects"] = list(existing_custom) + [category]
            plan.config = new_cfg
            db.session.add(plan)

    task_type = request.form.get("task_type", "Study").strip()[:30] or "Study"
    if task_type not in {"Study", "Revision", "PYQ", "Questions", "DPP", "Test", "Other"}:
        message = "Choose a valid study task type."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"ok": False, "error": message}), 400
        flash(message, "warning")
        return redirect(url_for("tracker.planner", plan_id=plan.id, date=date_str))

    topic = request.form.get("topic", "").strip()[:200]
    if not topic:
        topic = title[:200]

    question_target_raw = request.form.get("question_target", "").strip()
    try:
        question_target = int(question_target_raw) if question_target_raw else None
        if task_type in ("PYQ", "Questions", "DPP") and question_target is None:
            raise ValueError
        if question_target is not None and not 1 <= question_target <= 100000:
            raise ValueError
    except ValueError:
        message = "Enter a valid target between 0 and 100000."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"ok": False, "error": message}), 400
        flash(message, "warning")
        return redirect(url_for("tracker.planner", plan_id=plan.id, date=date_str))

    selected_test_id = request.form.get("zen_alpha_test_id", "").strip()
    selected_test = None
    configured_tests = plan.config.get("zen_alpha_tests", [])
    if not isinstance(configured_tests, list):
        configured_tests = []
    if selected_test_id:
        selected_test = next(
            (
                test
                for test in configured_tests
                if isinstance(test, dict) and str(test.get("id", "")) == selected_test_id
            ),
            None,
        )
        if not selected_test:
            message = "The selected Zen Alpha test is not available for this plan."
            if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
                return jsonify({"ok": False, "error": message}), 400
            flash(message, "warning")
            return redirect(url_for("tracker.planner", plan_id=plan.id, date=date_str))

    task_details = {
        "topic": topic,
        "task_type": task_type,
        "start_time": request.form.get("start_time", "").strip()[:5],
        "duration": request.form.get("duration", "").strip()[:20],
        "question_target": question_target if task_type in ("PYQ", "Questions", "DPP") else None,
        "zen_alpha_test_id": selected_test_id if selected_test and task_type == "Test" else "",
        "test_score": selected_test.get("score") if selected_test and task_type == "Test" else None,
        "test_name": (
            str(selected_test.get("name", ""))[:120]
            if selected_test and task_type == "Test"
            else request.form.get("test_name", "").strip()[:120]
            if task_type == "Test"
            else ""
        ),
        "test_type": request.form.get("test_type", "").strip()[:50] if task_type == "Test" else "",
        "link": request.form.get("link", "").strip()[:500] if task_type == "Other" else "",
        "remarks": request.form.get("remarks", "").strip()[:500],
    }

    if task_details["link"] and not re.match(
        r"^https?://[^\s]+$", task_details["link"], re.IGNORECASE
    ):
        message = "Please enter a valid HTTP or HTTPS link."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"ok": False, "error": message}), 400
        flash(message, "warning")
        return redirect(url_for("tracker.planner", plan_id=plan.id, date=date_str))

    if not title:
        flash("Task title cannot be empty.", "warning")
        return redirect(url_for("tracker.planner", plan_id=plan.id, date=date_str))

    task_date = planner_date(date_str)

    log = _get_or_create_planner_daily_log(plan, task_date)

    tasks = log.study_tasks
    new_task = {
        "id": str(uuid.uuid4())[:8],
        "title": title,
        "category": category,
        "completed": False,
        "created_at": datetime.now().isoformat(),
    }
    new_task.update(task_details)
    tasks.append(new_task)
    log.study_tasks = tasks
    db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify({"ok": True, "task": new_task, "completion_pct": log.completion_pct})

    if request.form.get("add_next") == "1":
        return redirect(
            url_for("tracker.planner", plan_id=plan.id, date=task_date.isoformat(), add_task="1")
        )

    flash("Task added to your study plan!", "success")
    return redirect(url_for("tracker.planner", plan_id=plan.id, date=task_date.isoformat()))


@tracker_bp.route("/<int:plan_id>/planner/task/toggle", methods=["POST"])
@login_required
def planner_toggle_task(plan_id):
    """Toggle completion for a study task or habit checkbox."""
    plan = _get_plan_or_404(plan_id)
    date_str = request.form.get("date", "").strip()
    task_id = request.form.get("task_id", "").strip()
    is_habit = request.form.get("is_habit") == "true"

    task_date = planner_date(date_str)

    log = _get_or_create_planner_daily_log(plan, task_date)

    new_val = False
    if is_habit:
        cb = log.checkboxes
        cb[task_id] = not cb.get(task_id, False)
        log.checkboxes = cb
        new_val = cb[task_id]
    else:
        tasks = log.study_tasks
        for t in tasks:
            if t.get("id") == task_id:
                t["completed"] = not t.get("completed", False)
                new_val = t["completed"]
                break
        log.study_tasks = tasks

    db.session.commit()
    return jsonify({"ok": True, "completed": new_val, "completion_pct": log.completion_pct})


@tracker_bp.route("/<int:plan_id>/planner/task/delete", methods=["POST"])
@login_required
def planner_delete_task(plan_id):
    """Delete a task from the daily study plan."""
    plan = _get_plan_or_404(plan_id)
    date_str = request.form.get("date", "").strip()
    task_id = request.form.get("task_id", "").strip()

    task_date = planner_date(date_str)

    log = DailyLog.query.filter_by(plan_id=plan.id, date=task_date).first()
    if not log:
        rel_day = relative_day(plan, task_date)
        if rel_day >= 1:
            log = DailyLog.query.filter_by(plan_id=plan.id, day_number=rel_day).first()
    if log:
        tasks = [t for t in log.study_tasks if t.get("id") != task_id]
        log.study_tasks = tasks
        db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify({"ok": True, "completion_pct": log.completion_pct if log else 0})

    flash("Task removed.", "info")
    return redirect(url_for("tracker.planner", plan_id=plan.id, date=task_date.isoformat()))


@tracker_bp.route("/<int:plan_id>/planner/reflection", methods=["POST"])
@login_required
def planner_save_reflection(plan_id):
    """Save daily reflection: learned, difficult, and improve."""
    plan = _get_plan_or_404(plan_id)
    date_str = request.form.get("date", "").strip()
    learned = request.form.get("learned", "").strip()
    difficult = request.form.get("difficult", "").strip()
    improve = request.form.get("improve", "").strip()

    task_date = planner_date(date_str)

    log = _get_or_create_planner_daily_log(plan, task_date)

    log.reflection = {"learned": learned, "difficult": difficult, "improve": improve}
    db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify({"ok": True, "message": "Daily reflection saved successfully!"})

    flash("Daily reflection saved!", "success")
    return redirect(url_for("tracker.planner", plan_id=plan.id, date=task_date.isoformat()))


@tracker_bp.route("/<int:plan_id>/planner/copy-yesterday", methods=["POST"])
@login_required
def planner_copy_yesterday(plan_id):
    """Copy incomplete or active tasks from yesterday into today's plan."""
    plan = _get_plan_or_404(plan_id)
    date_str = request.form.get("date", "").strip()

    curr_date = planner_date(date_str)

    prev_date = curr_date - timedelta(days=1)
    prev_log = DailyLog.query.filter_by(plan_id=plan.id, date=prev_date).first()
    if not prev_log:
        prev_day_num = relative_day(plan, prev_date)
        if prev_day_num >= 1:
            prev_log = DailyLog.query.filter_by(plan_id=plan.id, day_number=prev_day_num).first()
    if not prev_log or not prev_log.study_tasks:
        flash("No tasks found from yesterday to copy.", "info")
        return redirect(url_for("tracker.planner", plan_id=plan.id, date=curr_date.isoformat()))

    curr_log = _get_or_create_planner_daily_log(plan, curr_date)

    existing_titles = {t.get("title") for t in curr_log.study_tasks}
    new_tasks = list(curr_log.study_tasks)
    copied_count = 0

    for pt in prev_log.study_tasks:
        if pt.get("title") not in existing_titles:
            new_tasks.append(
                {
                    "id": str(uuid.uuid4())[:8],
                    "title": pt.get("title"),
                    "category": pt.get("category", "Study"),
                    "completed": False,
                    "created_at": datetime.now().isoformat(),
                }
            )
            copied_count += 1

    curr_log.study_tasks = new_tasks
    db.session.commit()

    flash(f"Copied {copied_count} task(s) from yesterday's plan!", "success")
    return redirect(url_for("tracker.planner", plan_id=plan.id, date=curr_date.isoformat()))


@tracker_bp.route("/<int:plan_id>/planner/set-target", methods=["POST"])
@login_required
def planner_set_target(plan_id):
    """Set target exam name and date."""
    plan = _get_plan_or_404(plan_id)
    exam_name = request.form.get("exam_name", "").strip() or "Target Exam"
    exam_date = request.form.get("exam_date", "").strip()

    cfg = plan.config
    cfg["exam_name"] = exam_name
    cfg["exam_date"] = exam_date
    plan.config = cfg
    db.session.commit()

    flash("Exam / Goal target date updated!", "success")
    date_str = request.form.get("date", "")
    return redirect(url_for("tracker.planner", plan_id=plan.id, date=date_str or None))


@tracker_bp.route("/<int:plan_id>/planner/ai-tutor", methods=["POST"])
@login_required
def planner_ai_tutor(plan_id):
    """Provide AI study tutoring tips and motivation."""
    plan = _get_plan_or_404(plan_id)

    # Generate structured study advice based on active plan context
    advice = (
        f"🎯 **Study Tip for {plan.name}:**\n\n"
        f"1. **Deep Work Block:** Tackle your most challenging topic first using a 50-minute focused sprint followed by a 10-minute active recall break.\n"
        f"2. **Active Retrieval:** Instead of re-reading notes, write down core formulas or pseudocode from memory before consulting solutions.\n"
        f"3. **Daily Reflection Power:** Fill out your 3 daily reflection prompts at the end of your session to lock in what worked and improve tomorrow!"
    )
    return jsonify({"ok": True, "response": advice})
