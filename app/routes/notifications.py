from app.output_safety import local_path
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, redirect, render_template, request, url_for, make_response
from flask_login import login_required, current_user
from app.models import Notification, Task, Project, OrgMember
from app.extensions import db, limiter

notifications_bp = Blueprint('notifications', __name__, url_prefix='/notifications')

@notifications_bp.route('/read/<int:notification_id>', methods=['POST'])
@login_required
def mark_read(notification_id):
    # POST-only: accepting GET would allow CSRF via <img src="..."> embeds.
    notif = Notification.query.filter_by(id=notification_id, user_id=current_user.id).first()
    if notif:
        notif.is_read = True
        db.session.commit()
        if local_path(notif.link):
            return redirect(notif.link)

    next_url = local_path(request.args.get('next'))
    return redirect(next_url or '/')

@notifications_bp.route('/read-all', methods=['POST'])
@login_required
def mark_all_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    return redirect(local_path(request.args.get('next')) or local_path(request.referrer) or '/')


def _private(template, **context):
    response = make_response(render_template(template, **context))
    response.headers["Cache-Control"] = "private, no-store"
    return response


def _preference_key():
    return f"inbox_{current_user.id}"


@notifications_bp.post("/preferences")
@login_required
def preferences():
    horizon = request.form.get("days")
    default = request.form.get("view")
    if horizon not in {"off", "0", "3", "7"} or default not in {"all", "unread"}:
        abort(400)
    response = redirect(url_for("notifications.inbox"))
    response.set_cookie(_preference_key(), horizon + "." + default, max_age=180 * 86400,
                        secure=request.is_secure, httponly=True, samesite="Lax", path="/notifications")
    return response


@notifications_bp.get("/")
@login_required
def inbox():
    days, _, default = request.cookies.get(_preference_key(), "").partition(".")
    if days not in {"off", "0", "3", "7"} or default not in {"all", "unread"}:
        days, default = "3", "all"
    view = request.args.get("view", default)
    if view not in {"all", "unread"}:
        abort(400)
    notices = Notification.query.filter_by(user_id=current_user.id)
    if view == "unread":
        notices = notices.filter_by(is_read=False)
    number = request.args.get("page", 1, type=int)
    if not 1 <= number <= 1000000:
        abort(400)
    page = notices.order_by(Notification.created_at.desc(), Notification.id.desc()).paginate(
        page=number, per_page=20, error_out=False)
    today = datetime.now(timezone.utc).date()
    reminders = []
    if days != "off":
        # An old assignment must not outlive current team access.
        member = db.session.query(OrgMember.id).filter(
            OrgMember.org_id == Project.org_id, OrgMember.user_id == current_user.id).exists()
        personal = db.and_(Task.project_id.is_(None), Task.user_id == current_user.id)
        assigned = db.and_(Task.assigned_to == current_user.id, member)
        reminders = (db.session.query(Task.title, Task.deadline, Task.project_id, Project.name)
                     .outerjoin(Project, Project.id == Task.project_id)
                     .filter(db.or_(personal, assigned), Task.status != "Completed",
                             Task.deadline <= today + timedelta(days=int(days)))
                     .order_by(Task.deadline, Task.id).limit(11).all())
    return _private("inbox.html", notices=page, view=view, default=default, days=days,
                    reminders=reminders, today=today)


def _project_access(project_id):
    project, role = (db.session.query(Project, OrgMember.role)
                     .join(OrgMember, OrgMember.org_id == Project.org_id)
                     .filter(Project.id == project_id, OrgMember.user_id == current_user.id)
                     .first_or_404())
    return project, role


@notifications_bp.get("/projects/<int:project_id>/activity")
@login_required
def activity(project_id):
    from app.services.timeline import project_events
    project, role = _project_access(project_id)
    return _private("projects/activity.html", project=project, admin=role == "Admin",
                    events=project_events(project.id))


@notifications_bp.get("/projects/<int:project_id>/brief")
@login_required
def brief(project_id):
    from sqlalchemy import case, func

    project, role = _project_access(project_id)
    today = datetime.now(timezone.utc).date()
    # Aggregate by delivery date so internal task titles never reach the client copy.
    rows = (db.session.query(Task.deadline, func.count(Task.id),
                             func.sum(case((Task.status == "Completed", 1), else_=0)))
            .filter(Task.project_id == project.id)
            .group_by(Task.deadline).order_by(Task.deadline.asc().nullslast()).all())
    total = sum(count for _, count, _ in rows)
    done = sum(complete for _, _, complete in rows)
    late = sum(count - complete for day, count, complete in rows if day and day < today)
    return _private("projects/brief.html", project=project, admin=role == "Admin",
                    today=today, rows=rows, total=total, done=done, late=late)


@notifications_bp.post("/projects/<int:project_id>/announce")
@login_required
@limiter.limit("10 per minute")
def announce(project_id):
    from app.models import Discussion
    from app.utils import notify_org_members
    project, role = _project_access(project_id)
    if role != "Admin":
        abort(403)
    title = request.form.get("title", "").strip()
    body = request.form.get("body", "").strip()
    if not title or not body or "\x00" in title + body or len(title) > 120 or len(body) > 2000:
        abort(400)
    post = Discussion(project_id=project.id, created_by=current_user.id,
                      title="Announcement · " + title, content=body)
    db.session.add(post)
    db.session.flush()
    link = url_for("discussions.view_discussion", discussion_id=post.id)
    notify_org_members(project.org_id, "Team announcement · " + title, link,
                       exclude_user_id=current_user.id)
    db.session.commit()
    return redirect(link)
