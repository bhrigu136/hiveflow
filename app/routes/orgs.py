import re
import csv
import io
import secrets
from app.output_safety import csv_text
from flask import Blueprint, render_template, request, redirect, url_for, flash, Response, g, make_response, abort, current_app
from flask_login import login_required, current_user
from app.models import Organization, OrgMember, Project, Task, User
from app.extensions import db, limiter
from app.utils import create_notification
from app.services.analytics import org_analytics, member_task_breakdown
from app.authz import project_scope, is_org_member, require_org_admin, by_slug, redirect_flash, abort_status

orgs_bp = Blueprint('orgs', __name__, url_prefix='/orgs')

def generate_slug(name):
    # Convert to lowercase and replace non-alphanumeric with hyphens
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')

    # Ensure uniqueness
    original_slug = slug
    counter = 1
    while Organization.query.filter_by(slug=slug).first() is not None:
        slug = f"{original_slug}-{counter}"
        counter += 1

    return slug

@orgs_bp.route('/')
@login_required
def list_orgs():
    workspaces = (db.session.query(Organization, OrgMember.role)
                  .join(OrgMember, OrgMember.org_id == Organization.id)
                  .filter(OrgMember.user_id == current_user.id)
                  .order_by(Organization.name).all())
    response = make_response(render_template('orgs/list.html', workspaces=workspaces))
    response.cache_control.no_store = True
    return response

@orgs_bp.route('/create', methods=['GET', 'POST'])
@login_required
def create_org():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()

        if not name:
            flash('Organization name is required.', 'danger')
            return redirect(url_for('orgs.create_org'))

        if Organization.query.filter_by(name=name).first():
            flash('An organization with this name already exists.', 'danger')
            return redirect(url_for('orgs.create_org'))

        slug = generate_slug(name)
        invite_code = secrets.token_urlsafe(12)

        new_org = Organization(
            name=name,
            slug=slug,
            description=description,
            invite_code=invite_code,
            created_by=current_user.id
        )
        db.session.add(new_org)
        db.session.flush() # Get the new org's ID

        # Add creator as Admin
        member = OrgMember(org_id=new_org.id, user_id=current_user.id, role="Admin")
        db.session.add(member)



        db.session.commit()
        flash(f'Organization "{name}" created successfully!', 'success')
        return redirect(url_for('orgs.dashboard', slug=new_org.slug))

    return render_template('orgs/create.html')

@orgs_bp.route('/join', methods=['POST'])
@login_required
@limiter.limit("5 per minute", error_message="Too many join attempts. Please wait.")
def join_org():
    invite_code = request.form.get('invite_code', '').strip()

    if not invite_code:
        flash('Invite code is required.', 'danger')
        return redirect(url_for('orgs.list_orgs'))

    org = Organization.query.filter_by(invite_code=invite_code).with_for_update().first()

    if not org:
        flash('Invalid invite code. Check capitalization or ask your teammate for the code again.', 'danger')
        return redirect(url_for('orgs.list_orgs'))

    # Check if already a member
    if is_org_member(org.id):
        flash(f'You are already a member of {org.name}.', 'info')
        return redirect(url_for('orgs.dashboard', slug=org.slug))

    # Join org
    member = OrgMember(org_id=org.id, user_id=current_user.id, role="Member")
    db.session.add(member)

    # Notify every existing team member that someone new joined.
    # Existing members are queried BEFORE adding the new one above (the new row
    # isn't flushed yet, so this query returns the original member list).
    actor_name = current_user.name or current_user.username
    link = url_for('orgs.dashboard', slug=org.slug)
    existing_members = OrgMember.query.filter_by(org_id=org.id).all()
    for m in existing_members:
        if m.user_id == current_user.id:
            continue
        if m.user_id == org.created_by:
            # Personalised message for the team creator
            create_notification(
                m.user_id,
                f"{actor_name} joined your team '{org.name}'",
                link,
            )
        else:
            create_notification(
                m.user_id,
                f"{actor_name} joined the team '{org.name}'",
                link,
            )

    db.session.commit()

    flash(f'Successfully joined {org.name}!', 'success')
    return redirect(url_for('orgs.dashboard', slug=org.slug))

@orgs_bp.post('/<slug>/rotate-invite')
@login_required
@require_org_admin(by_slug(), redirect_flash(
    'orgs.list_orgs', 'Only team admins can replace invite codes.'))
def rotate_invite(slug):
    org = g.authz_obj
    org.invite_code = secrets.token_urlsafe(12)
    db.session.commit()
    flash("Invite code replaced. The old code no longer works.", "success")
    return redirect(url_for("orgs.dashboard", slug=slug))


@orgs_bp.post('/<slug>/members/<int:user_id>/role')
@login_required
@require_org_admin(by_slug(), abort_status(403))
def change_member_role(slug, user_id):
    org = g.authz_obj
    if current_user.id != org.created_by or user_id == org.created_by:
        abort(403)
    role = request.form.get('role')
    if role not in ('Admin', 'Member'):
        abort(400)
    previous = 'Member' if role == 'Admin' else 'Admin'
    # Scope the write and check the expected role in the same statement.
    changed = OrgMember.query.filter_by(
        org_id=org.id, user_id=user_id, role=previous
    ).update({OrgMember.role: role}, synchronize_session=False)
    if not changed:
        db.session.rollback()
        abort(409)
    db.session.commit()
    current_app.logger.info('member_role_changed org=%s actor=%s target=%s role=%s',
                            org.id, current_user.id, user_id, role)
    flash(f'Team role changed to {role}.', 'success')
    return redirect(url_for('orgs.dashboard', slug=slug, _anchor='members',
                            members=request.form.get('page', 1, type=int)))


@orgs_bp.route('/<slug>')
@login_required
def dashboard(slug):
    # Preserve the missing-resource 404 and the non-member redirect in one lookup.
    org, membership = (db.session.query(Organization, OrgMember)
        .outerjoin(OrgMember, db.and_(OrgMember.org_id == Organization.id,
                                     OrgMember.user_id == current_user.id))
        .filter(Organization.slug == slug).first_or_404())
    if not membership:
        flash('You do not have permission to view this organization.', 'danger')
        return redirect(url_for('orgs.list_orgs'))

    roster = (db.session.query(OrgMember.role, User.id, User.username, User.name, User.profile_picture)
              .join(User, User.id == OrgMember.user_id).filter(OrgMember.org_id == org.id))
    member_count = (db.session.query(db.func.count(OrgMember.id))
                    .filter(OrgMember.org_id == org.id).scalar())
    last_page = max(1, (member_count + 11) // 12)
    page = max(1, min(last_page, request.args.get("members", 1, type=int)))
    members = roster.order_by(OrgMember.id).offset((page - 1) * 12).limit(12).all()
    projects = (db.session.query(
        Project, db.func.count(Task.id),
        db.func.count(Task.id).filter(Task.status == "Completed"),
    ).outerjoin(Task, Task.project_id == Project.id)
        .filter(Project.org_id == org.id, project_scope(current_user.id)).group_by(Project.id).order_by(Project.id).all())
    response = make_response(render_template("orgs/dashboard.html", org=org, membership=membership,
                           members=members, projects=projects, member_count=member_count,
                           page=page, last_page=last_page))
    response.cache_control.no_store = True
    return response

@orgs_bp.route('/<slug>/analytics')
@login_required
@require_org_admin(by_slug(), redirect_flash(
    'orgs.dashboard', 'You do not have permission to view organization analytics.',
    values=lambda a: {'slug': a.obj.slug}))
def analytics(slug):
    org = g.authz_obj

    project_ids = [p.id for p in org.projects]
    tasks = Task.query.filter(Task.project_id.in_(project_ids)).all() if project_ids else []

    members_data = member_task_breakdown(org.members, tasks)

    stats = org_analytics(org.id)
    return render_template('orgs/analytics.html', org=org, members_data=members_data, stats=stats)


@orgs_bp.route('/<slug>/analytics/export.csv')
@login_required
@require_org_admin(by_slug(), redirect_flash(
    'orgs.dashboard', 'You do not have permission to export analytics.',
    values=lambda a: {'slug': a.obj.slug}))
def analytics_export(slug):
    org = g.authz_obj

    stats = org_analytics(org.id)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['Metric', 'Value'])
    for label, key in (('Total tasks', 'total'), ('Completed', 'completed'),
                       ('In progress', 'working'), ('Pending', 'pending'),
                       ('Overdue', 'overdue'), ('Completion rate %', 'completion_rate')):
        writer.writerow([label, stats['totals'][key]])
    writer.writerow([])
    writer.writerow(['Member', 'Assigned', 'Completed'])
    for m in stats['members']:
        writer.writerow([csv_text(m['name']), m['total'], m['completed']])

    return Response(buf.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': f'attachment; filename={org.slug}-analytics.csv'})


@orgs_bp.get("/<slug>/pilot")
@login_required
def pilot(slug):
    """Show one team's current progress without collecting visitor events."""
    from flask import abort
    from app.models import TaskComment

    org = (Organization.query.join(OrgMember, OrgMember.org_id == Organization.id)
           .filter(Organization.slug == slug, OrgMember.user_id == current_user.id)
           .first_or_404())
    projects = (Project.query.with_entities(Project.id, Project.name)
                .filter_by(org_id=org.id).filter(project_scope(current_user.id)).order_by(Project.id.desc()).all())
    project = projects[0] if projects else None
    if "project" in request.args:
        selected = request.args["project"]
        project = next((p for p in projects if str(p.id) == selected), None)
        if not project:
            abort(404)

    pair = OrgMember.query.filter_by(org_id=org.id).limit(2).count() == 2
    task = None
    if project:
        assigned = db.and_(
            Task.assigned_to != db.func.coalesce(Task.created_by, Task.user_id),
            db.session.query(OrgMember.id).filter(
                OrgMember.org_id == org.id, OrgMember.user_id == Task.assigned_to
            ).exists(),
        )
        commented = db.session.query(TaskComment.id).filter(
            TaskComment.task_id == Task.id, TaskComment.created_by == Task.assigned_to
        ).exists()
        # Keep assignment, comment and completion on the same task.
        stage = db.case(
            (db.and_(assigned, commented, Task.status == "Completed"), 4),
            (db.and_(assigned, commented), 3),
            (assigned, 2), else_=1,
        ).label("stage")
        task = (db.session.query(Task.title, stage).filter(Task.project_id == project.id)
                .order_by(stage.desc(), Task.id.desc()).first())
    steps = [pair, bool(project)] + [bool(task and task.stage >= n) for n in range(1, 5)]
    response = Response(render_template("orgs/pilot.html", org=org, projects=projects,
                                        project=project, task=task, steps=steps,
                                        next_step=next((i for i, done in enumerate(steps) if not done), 6)))
    response.headers["Cache-Control"] = "private, no-store"
    return response


@orgs_bp.get("/<slug>/weekly", defaults={"export": False})
@orgs_bp.get("/<slug>/weekly.csv", defaults={"export": True})
@login_required
@require_org_admin(by_slug(), redirect_flash(
    "orgs.dashboard", "Only team admins can view weekly reports.",
    values=lambda a: {"slug": a.obj.slug}))
def weekly(slug, export):
    from flask import abort
    from app.services.weekly import weekly_summary

    org = g.authz_obj
    projects = (Project.query.with_entities(Project.id, Project.name)
                .filter_by(org_id=org.id).order_by(Project.name, Project.id).all())
    selected = request.args.get("project", "")
    project = next((item for item in projects if str(item.id) == selected), None)
    if len(request.args.getlist("project")) > 1 or (selected and not project):
        abort(404)
    if export and not project:
        abort(400)
    stats = weekly_summary(org.id, project.id if project else None, details=not export)
    if export:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerows([
            ("Project", csv_text(project.name)),
            ("Period start (UTC)", stats["start"]), ("Through (UTC)", stats["today"]),
            ("Tasks added", stats["created"]), ("Tasks completed", stats["finished"]),
            ("Task comments", stats["comments"]), ("Previous period start", stats["previous"]),
            ("Previous period end", stats["prior_end"]), ("Previous completions", stats["prior"]),
            ("Open now", stats["open"]), ("Due today", stats["due"]),
            ("Overdue now", stats["overdue"]), ("Overdue without an assignee", stats["unassigned"]),
        ])
        response = Response(buf.getvalue(), mimetype="text/csv")
        response.headers["Content-Disposition"] = (
            f'attachment; filename="project-{project.id}-{stats["today"]}.csv"')
    else:
        response = Response(render_template("orgs/weekly.html", org=org, projects=projects,
                                            project=project, stats=stats))
    response.headers["Cache-Control"] = "private, no-store"
    return response
