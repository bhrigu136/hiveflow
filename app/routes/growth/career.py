"""Growth tracker career."""

from datetime import date, datetime

from flask import flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.extensions import db
from app.routes.growth import tracker_bp
from app.routes.growth.access import _get_plan_or_404, _require_module, plan_record
from app.tracker_models import (
    InterviewRecord,
    JobApplication,
    SkillRating,
    TopicEntry,
)

# TOPIC TRACKER (DSA / SQL / Data Science / Custom)


@tracker_bp.route("/<int:plan_id>/topics/<category>", methods=["GET", "POST"])
@login_required
def topics(plan_id, category):
    plan = _get_plan_or_404(plan_id)
    redirect_resp = _require_module(plan, "topics")
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        action = request.form.get("action", "update")

        if action == "add":
            topic_name = request.form.get("topic", "").strip()
            target = request.form.get("target", 10, type=int)
            if topic_name:
                max_order = (
                    db.session.query(db.func.max(TopicEntry.sort_order))
                    .filter_by(plan_id=plan.id, category=category)
                    .scalar()
                    or 0
                )
                entry = TopicEntry(
                    plan_id=plan.id,
                    category=category,
                    topic=topic_name,
                    target_count=target,
                    solved_count=0,
                    sort_order=max_order + 1,
                )
                db.session.add(entry)
                db.session.commit()
                flash(f'Topic "{topic_name}" added!', "success")

        elif action == "update":
            entry_id = request.form.get("entry_id", 0, type=int)
            entry = plan_record(TopicEntry, plan, entry_id, category=category)
            solved = request.form.get("solved", "0")
            notes = request.form.get("notes", "").strip()
            try:
                entry.solved_count = int(solved)
            except ValueError:
                pass
            entry.notes = notes or None
            db.session.commit()
            flash("Progress updated!", "success")

        elif action == "delete":
            entry_id = request.form.get("entry_id", 0, type=int)
            entry = plan_record(TopicEntry, plan, entry_id, category=category)
            db.session.delete(entry)
            db.session.commit()
            flash("Topic removed.", "info")

        return redirect(url_for("tracker.topics", plan_id=plan_id, category=category))

    entries = (
        TopicEntry.query.filter_by(plan_id=plan.id, category=category)
        .order_by(TopicEntry.sort_order)
        .all()
    )

    total_target = sum(e.target_count for e in entries)
    total_solved = sum(e.solved_count for e in entries)
    overall_pct = int((total_solved / total_target) * 100) if total_target else 0

    # Find category label from config
    config = plan.config
    cat_label = category.upper()
    for cat in config.get("topic_categories", []):
        if cat["key"] == category:
            cat_label = cat["label"]
            break

    return render_template(
        "tracker/topics.html",
        plan=plan,
        category=category,
        cat_label=cat_label,
        entries=entries,
        total_target=total_target,
        total_solved=total_solved,
        overall_pct=overall_pct,
    )


# JOB APPLICATIONS


@tracker_bp.route("/<int:plan_id>/jobs", methods=["GET", "POST"])
@login_required
def jobs(plan_id):
    plan = _get_plan_or_404(plan_id)
    redirect_resp = _require_module(plan, "jobs")
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        company = request.form.get("company", "").strip()
        role = request.form.get("role", "").strip()
        platform = request.form.get("platform", "").strip()
        status = request.form.get("status", "Applied")
        date_str = request.form.get("date", "")
        interview_date_str = request.form.get("interview_date", "")
        result = request.form.get("result", "")
        salary = request.form.get("salary", "").strip()
        notes = request.form.get("notes", "").strip()

        if not company or not role:
            flash("Company and Role are required.", "danger")
            return redirect(url_for("tracker.jobs", plan_id=plan_id))

        try:
            app_date = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else date.today()
        except ValueError:
            app_date = date.today()

        interview_date = None
        if interview_date_str:
            try:
                interview_date = datetime.strptime(interview_date_str, "%Y-%m-%d").date()
            except ValueError:
                pass

        job = JobApplication(
            plan_id=plan.id,
            date=app_date,
            company=company,
            role=role,
            platform=platform or None,
            status=status,
            interview_date=interview_date,
            result=result or None,
            salary_offered=salary or None,
            notes=notes or None,
        )
        db.session.add(job)
        db.session.commit()
        flash("Job application added!", "success")
        return redirect(url_for("tracker.jobs", plan_id=plan_id))

    apps = (
        JobApplication.query.filter_by(plan_id=plan.id).order_by(JobApplication.date.desc()).all()
    )

    # Stats
    total = len(apps)
    interviews = sum(1 for a in apps if a.status == "Interview")
    rejections = sum(1 for a in apps if a.result == "Rejected")
    offers = sum(1 for a in apps if a.result == "Selected" or a.status == "Offered")
    response_rate = int(((interviews + offers + rejections) / total) * 100) if total else 0

    return render_template(
        "tracker/jobs.html",
        plan=plan,
        apps=apps,
        total=total,
        interviews=interviews,
        rejections=rejections,
        offers=offers,
        response_rate=response_rate,
    )


@tracker_bp.route("/<int:plan_id>/jobs/<int:job_id>/edit", methods=["POST"])
@login_required
def edit_job(plan_id, job_id):
    plan = _get_plan_or_404(plan_id)
    job = plan_record(JobApplication, plan, job_id)

    job.company = request.form.get("company", job.company).strip()
    job.role = request.form.get("role", job.role).strip()
    job.platform = request.form.get("platform", "").strip() or None
    job.status = request.form.get("status", job.status)
    job.result = request.form.get("result", "").strip() or None
    job.salary_offered = request.form.get("salary", "").strip() or None
    job.notes = request.form.get("notes", "").strip() or None

    interview_date_str = request.form.get("interview_date", "")
    if interview_date_str:
        try:
            job.interview_date = datetime.strptime(interview_date_str, "%Y-%m-%d").date()
        except ValueError:
            pass
    else:
        job.interview_date = None

    db.session.commit()
    flash("Job application updated!", "success")
    return redirect(url_for("tracker.jobs", plan_id=plan_id))


@tracker_bp.route("/<int:plan_id>/jobs/<int:job_id>/delete", methods=["POST"])
@login_required
def delete_job(plan_id, job_id):
    plan = _get_plan_or_404(plan_id)
    job = plan_record(JobApplication, plan, job_id)
    db.session.delete(job)
    db.session.commit()
    flash("Job application deleted.", "info")
    return redirect(url_for("tracker.jobs", plan_id=plan_id))


# INTERVIEWS


@tracker_bp.route("/<int:plan_id>/interviews", methods=["GET", "POST"])
@login_required
def interviews(plan_id):
    plan = _get_plan_or_404(plan_id)
    redirect_resp = _require_module(plan, "interviews")
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        company = request.form.get("company", "").strip()
        date_str = request.form.get("date", "")
        round_name = request.form.get("round_name", "").strip()
        questions = request.form.get("questions", "").strip()
        rating = request.form.get("rating", "")
        weak_areas = request.form.get("weak_areas", "").strip()
        result = request.form.get("result", "")
        followup = request.form.get("followup") == "on"

        if not company:
            flash("Company name is required.", "danger")
            return redirect(url_for("tracker.interviews", plan_id=plan_id))

        try:
            int_date = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else date.today()
        except ValueError:
            int_date = date.today()

        try:
            rating_val = int(rating) if rating else None
        except ValueError:
            rating_val = None

        record = InterviewRecord(
            plan_id=plan.id,
            company=company,
            date=int_date,
            round_name=round_name or None,
            questions_asked=questions or None,
            performance_rating=rating_val,
            weak_areas=weak_areas or None,
            result=result or None,
            followup_required=followup,
        )
        db.session.add(record)
        db.session.commit()
        flash("Interview recorded!", "success")
        return redirect(url_for("tracker.interviews", plan_id=plan_id))

    records = (
        InterviewRecord.query.filter_by(plan_id=plan.id).order_by(InterviewRecord.date.desc()).all()
    )
    return render_template("tracker/interviews.html", plan=plan, records=records)


@tracker_bp.route("/<int:plan_id>/interviews/<int:int_id>/delete", methods=["POST"])
@login_required
def delete_interview(plan_id, int_id):
    plan = _get_plan_or_404(plan_id)
    record = plan_record(InterviewRecord, plan, int_id)
    db.session.delete(record)
    db.session.commit()
    flash("Interview record deleted.", "info")
    return redirect(url_for("tracker.interviews", plan_id=plan_id))


# SKILL MATRIX


@tracker_bp.route("/<int:plan_id>/skills", methods=["GET", "POST"])
@login_required
def skills(plan_id):
    plan = _get_plan_or_404(plan_id)
    redirect_resp = _require_module(plan, "skills")
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        ratings = SkillRating.query.filter_by(plan_id=plan.id).all()
        for sr in ratings:
            val = request.form.get(f"skill_{sr.id}", "")
            try:
                sr.rating = max(1, min(10, int(val)))
            except (ValueError, TypeError):
                pass
        db.session.commit()
        flash("Skills updated!", "success")
        return redirect(url_for("tracker.skills", plan_id=plan_id))

    ratings = SkillRating.query.filter_by(plan_id=plan.id).order_by(SkillRating.id).all()
    return render_template("tracker/skills.html", plan=plan, ratings=ratings)
