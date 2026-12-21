"""An account receives only the snapshots explicitly shared with it."""
from datetime import datetime, timezone

from flask import Blueprint, abort, redirect, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import case, func

from app.extensions import db, limiter
from app.models import ClientReport, Notification, OrgMember, Task, User
from app.routes.notifications import _private, _project_access

portal = Blueprint("portal", __name__, url_prefix="/portal")


def _admin(project_id):
    project, role = _project_access(project_id)
    if role != "Admin":
        abort(403)
    return project


def _mine():
    if not current_user.email_verified:
        abort(403)
    return ClientReport.query.filter_by(recipient_id=current_user.id, revoked=None)


def _pages(query):
    return query.order_by(ClientReport.created.desc(), ClientReport.id.desc()).paginate(
        per_page=15, error_out=True)


@portal.get("/")
@login_required
def index():
    return _private("portal/index.html", page=_pages(_mine()))


@portal.get("/projects/<int:project_id>")
@login_required
def manage(project_id):
    project = _admin(project_id)
    reports = ClientReport.query.filter_by(project_id=project.id)
    page = _pages(reports)
    recipients = dict(db.session.query(User.id, User.email).filter(
        User.id.in_([item.recipient_id for item in page.items])).all())
    return _private("portal/index.html", project=project, page=page, recipients=recipients,
                    latest=reports.order_by(ClientReport.created.desc()).first())


@portal.post("/projects/<int:project_id>")
@login_required
@limiter.limit("10 per minute")
def publish(project_id):
    project = _admin(project_id)
    fields = {}
    for key, limit in (("brand", 100), ("milestone", 120), ("summary", 2000),
                       ("accent", 10), ("email", 254)):
        value = request.form.get(key, "").strip()
        if not value or len(value) > limit or "\x00" in value:
            abort(400)
        fields[key] = value
    if fields["accent"] not in {"pine", "ocean", "plum"}:
        abort(400)
    user = User.query.filter_by(email=fields.pop("email").lower(), email_verified=True).first()
    if not user:
        return "Enter the email of a verified HiveFlow account.", 400
    total, done = db.session.query(func.count(Task.id), func.count(
        case((Task.status == "Completed", 1)))).filter_by(project_id=project.id).one()
    report = ClientReport(project_id=project.id, recipient_id=user.id, total=total, done=done, **fields)
    db.session.add(report)
    db.session.flush()
    db.session.add(Notification(user_id=user.id, message="A milestone is ready for review",
                                link=url_for("portal.review", key=report.id)))
    db.session.commit()
    return redirect(url_for("portal.manage", project_id=project.id))


@portal.post("/projects/<int:project_id>/<key>/revoke")
@login_required
def revoke(project_id, key):
    _admin(project_id)
    changed = ClientReport.query.filter_by(project_id=project_id, id=key, revoked=None).update(
        {"revoked": datetime.now(timezone.utc)})
    if not changed:
        abort(404)
    db.session.commit()
    return redirect(url_for("portal.manage", project_id=project_id))


@portal.get("/reports/<key>")
@login_required
def review(key):
    return _private("portal/report.html", report=_mine().filter_by(id=key).first_or_404())


@portal.post("/reports/<key>")
@login_required
@limiter.limit("15 per minute")
def respond(key):
    query = _mine().filter_by(id=key)
    report = query.first_or_404()
    choice = request.form.get("decision")
    note = request.form.get("feedback", "").strip()
    if (choice not in {"Approved", "Changes requested"} or len(note) > 1500
            or "\x00" in note or (choice == "Changes requested" and not note)):
        abort(400)
    if not query.filter_by(decision=None).update(dict(
            decision=choice, feedback=note, responded=datetime.now(timezone.utc))):
        abort(409)
    from app.models import Project
    admins = db.session.query(OrgMember.user_id).join(
        Project, Project.org_id == OrgMember.org_id).filter(
        Project.id == report.project_id, OrgMember.role == "Admin")
    for (user_id,) in admins:
        db.session.add(Notification(user_id=user_id, message="Milestone review: " + choice,
                                    link=url_for("portal.manage", project_id=report.project_id)))
    db.session.commit()
    return redirect(url_for("portal.review", key=key))
