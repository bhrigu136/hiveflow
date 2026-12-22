import csv
import io
from app.output_safety import csv_text
from flask import abort, make_response, Blueprint, render_template, request, redirect, url_for, flash, Response, g
from flask_login import login_required, current_user
from sqlalchemy.orm import joinedload
from app.models import OrgMember, Project, Task, TaskComment, User
from app.extensions import db
from app.utils import notify_project_user
from app.services.analytics import project_analytics, member_task_breakdown
from app.services.github import connect_repository
from app.authz import project_roster, abort_status
from app.models import ProjectGrant
from app.authz import (require_org_member, require_org_admin,
                       by_slug, by_project, redirect_flash)

projects_bp = Blueprint('projects', __name__, url_prefix='/projects')

@projects_bp.route('/<org_slug>/create', methods=['GET', 'POST'])
@login_required
@require_org_member(by_slug('org_slug'), redirect_flash(
    'orgs.list_orgs', 'You do not have permission to create projects here.'))
def create_project(org_slug):
    org = g.authz_obj

    candidates = (OrgMember.query.filter_by(org_id=org.id, role='Member')
                  .options(joinedload(OrgMember.user)).all())
    if request.method == 'POST':
        restricted = request.form.get('visibility', 'team')
        selected = set(request.form.getlist('members'))
        if (restricted not in ('team', 'restricted')
                or not selected.issubset({str(m.id) for m in candidates})
        ):
            abort(400)
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        repo_url = request.form.get('repo_url', '').strip()

        if not name:
            flash('Project name is required.', 'danger')
            return redirect(url_for('projects.create_project', org_slug=org_slug))

        if len(name) > 100:
            flash('Project name must be 100 characters or less.', 'danger')
            return redirect(url_for('projects.create_project', org_slug=org_slug))

        if len(description) > 2000:
            flash('Project description must be 2000 characters or less.', 'danger')
            return redirect(url_for('projects.create_project', org_slug=org_slug))

        if repo_url and len(repo_url) > 500:
            flash('Repository URL must be 500 characters or less.', 'danger')
            return redirect(url_for('projects.create_project', org_slug=org_slug))

        new_project = Project(
            name=name,
            description=description,
            org_id=org.id,
            created_by=current_user.id, restricted=restricted == "restricted"
        )
        db.session.add(new_project)
        db.session.flush() # flush to get new_project.id

        if new_project.restricted:
            for member in candidates:
                if str(member.id) in selected or member.user_id == current_user.id:
                    db.session.add(ProjectGrant(project_id=new_project.id, membership_id=member.id))

        if repo_url:
            try:
                connect_repository(new_project, repo_url, current_user.id)
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), 'danger')
                return redirect(url_for('projects.create_project', org_slug=org_slug))


        db.session.commit()

        flash(f'Project "{name}" created successfully!', 'success')
        return redirect(url_for('orgs.dashboard', slug=org.slug))

    return render_template('projects/create.html', org=org, candidates=candidates)

@projects_bp.route('/<int:project_id>')
@login_required
def dashboard(project_id):
    # Preserve the missing-resource 404 and the non-member redirect in one lookup.
    project, membership = (db.session.query(Project, OrgMember)
        .outerjoin(OrgMember, db.and_(OrgMember.org_id == Project.org_id,
                                     OrgMember.user_id == current_user.id))
        .options(joinedload(Project.organization))
        .filter(Project.id == project_id).first_or_404())
    org = project.organization
    if not membership:
        flash('You do not have permission to view this project.', 'danger')
        return redirect(url_for('orgs.list_orgs'))

    if project.restricted and not project_roster(project).filter_by(user_id=current_user.id).first():
        abort(404)

    # Limit each lane independently, so a backlog cannot hide work in progress.
    size = 8
    totals = dict(db.session.query(Task.status, db.func.count(Task.id))
                  .filter(Task.project_id == project.id).group_by(Task.status).all())
    pages = {}
    limits = {}
    for status, key in (("Pending", "pending"), ("Working", "working"), ("Completed", "done")):
        limits[key] = max(1, (totals.get(status, 0) + size - 1) // size)
        pages[key] = max(1, min(limits[key], request.args.get(key, 1, type=int)))
    ranked = db.session.query(
        Task.id, Task.status, db.func.row_number().over(
            partition_by=Task.status, order_by=Task.id.desc()).label("pos"),
    ).filter(Task.project_id == project.id).subquery()

    expanded = request.args.get("thread", type=int)
    if expanded is not None and 0 < expanded < 2**31:
        # Keep old comment links usable when newer tasks push a thread down.
        target = db.session.query(ranked.c.status, ranked.c.pos).filter(ranked.c.id == expanded).first()
        if target:
            key = {"Pending": "pending", "Working": "working", "Completed": "done"}.get(target.status)
            if key:
                pages[key] = (target.pos - 1) // size + 1

    def lane(status, key):
        end = pages[key] * size
        return db.and_(ranked.c.status == status, ranked.c.pos.between(end - size + 1, end))

    tasks = (Task.query.join(ranked, ranked.c.id == Task.id)
             .filter(db.or_(lane("Pending", "pending"), lane("Working", "working"),
                            lane("Completed", "done")))
             .options(joinedload(Task.assignee).load_only(User.name, User.username, User.profile_picture))
             .order_by(Task.id.desc()).all())
    comments = {task.id: [] for task in tasks}
    # Fetch one preview per collapsed card. Scope expanded threads to this board.
    counts = {task.id: 0 for task in tasks}
    if comments:
        stats = (db.session.query(
            TaskComment.task_id, db.func.count().label("total"),
            db.func.max(TaskComment.id).label("latest"))
            .filter(TaskComment.task_id.in_(comments))
            .group_by(TaskComment.task_id).subquery())
        selection = TaskComment.id == stats.c.latest
        if expanded in comments:
            selection = db.or_(selection, TaskComment.task_id == expanded)
        # Read counts and previews in one snapshot, including every row of an open thread.
        previews = (db.session.query(TaskComment, stats.c.total)
                    .join(stats, stats.c.task_id == TaskComment.task_id)
                    .join(Task, Task.id == TaskComment.task_id)
                    .filter(Task.project_id == project.id, selection)
                    .options(joinedload(TaskComment.creator).load_only(User.name, User.username))
                    .order_by(TaskComment.id))
        for comment, total in previews:
            counts[comment.task_id] = total
            comments[comment.task_id].append(comment)

    # Separate tasks by status for a Kanban view
    pending_tasks = [t for t in tasks if t.status == 'Pending']
    working_tasks = [t for t in tasks if t.status == 'Working']
    completed_tasks = [t for t in tasks if t.status == 'Completed']

    # Get organization members for task assignment
    org_members = (db.session.query(User.id, User.username, User.name, User.profile_picture)
                   .join(OrgMember, OrgMember.user_id == User.id)
                   .filter(OrgMember.id.in_(project_roster(project).with_entities(OrgMember.id).statement)).order_by(OrgMember.id).all())

    def lane_link(key, number):
        return url_for("projects.dashboard", project_id=project.id, _anchor=key,
                       **{**pages, key: number})



    is_admin = membership.role == 'Admin'

    access_choices = []
    if project.restricted and is_admin:
        access_choices = (OrgMember.query.filter_by(org_id=org.id, role="Member")
                          .options(joinedload(OrgMember.user)).order_by(OrgMember.id).all())

    response = make_response(render_template('projects/dashboard.html', access_choices=access_choices,
                           allowed_ids={member.id for member in org_members},
                           project=project,
                           org=org,
                           pending_tasks=pending_tasks, comments=comments,
                           comment_counts=counts, expanded=expanded, totals=totals,
                           pages=pages, limits=limits, lane_link=lane_link,
                           working_tasks=working_tasks,
                           completed_tasks=completed_tasks,
                           org_members=org_members,
                           is_admin=is_admin))
    response.cache_control.no_store = True
    return response

@projects_bp.route('/<int:project_id>/task/add', methods=['POST'])
@login_required
@require_org_member(by_project(),
                    redirect_flash('orgs.list_orgs', 'Permission denied.'))
def add_task(project_id):
    project = g.authz_obj
    org = project.organization

    title = request.form.get('title', '').strip()
    description = request.form.get('description', '').strip()
    priority = request.form.get('priority', 'Medium')
    assigned_to = request.form.get('assigned_to')

    if not title:
        flash('Task title is required.', 'danger')
        return redirect(url_for('projects.dashboard', project_id=project.id))

    if len(title) > 100:
        flash('Task title must be 100 characters or less.', 'danger')
        return redirect(url_for('projects.dashboard', project_id=project.id))

    if description and len(description) > 5000:
        flash('Task description must be 5000 characters or less.', 'danger')
        return redirect(url_for('projects.dashboard', project_id=project.id))

    # Validate that the assigned user is actually a member of this org
    validated_assigned_to = None
    if assigned_to:
        try:
            assigned_id = int(assigned_to)
        except (ValueError, TypeError):
            flash('Invalid assignment.', 'danger')
            return redirect(url_for('projects.dashboard', project_id=project.id))
        assignee_membership = project_roster(project).filter_by(
            org_id=org.id, user_id=assigned_id
        ).first()
        if not assignee_membership:
            flash('You can only assign tasks to members of this organization.', 'danger')
            return redirect(url_for('projects.dashboard', project_id=project.id))
        validated_assigned_to = assigned_id

    new_task = Task(
        title=title,
        description=description if description else None,
        priority=priority,
        project_id=project.id,
        user_id=current_user.id,
        created_by=current_user.id,
        assigned_to=validated_assigned_to,
        status='Pending'
    )

    db.session.add(new_task)


    if new_task.assigned_to and new_task.assigned_to != current_user.id:
        notify_project_user(project,
            new_task.assigned_to,
            f"{current_user.name or current_user.username} assigned you a task: {title}",
            url_for('projects.dashboard', project_id=project.id)
        )

    db.session.commit()

    flash('Task added successfully.', 'success')
    return redirect(url_for('projects.dashboard', project_id=project.id))

@projects_bp.route('/<int:project_id>/analytics')
@login_required
@require_org_admin(by_project(), redirect_flash(
    'projects.dashboard', 'You do not have permission to view project analytics.',
    values=lambda a: {'project_id': a.obj.id}))
def analytics(project_id):
    project = g.authz_obj
    org = project.organization

    tasks = Task.query.filter_by(project_id=project.id).all()

    members_data = member_task_breakdown(org.members, tasks)

    stats = project_analytics(project.id)
    return render_template('projects/analytics.html', project=project, org=org,
                           members_data=members_data, stats=stats)


@projects_bp.route('/<int:project_id>/analytics/export.csv')
@login_required
@require_org_admin(by_project(), redirect_flash(
    'projects.dashboard', 'You do not have permission to export analytics.',
    values=lambda a: {'project_id': a.obj.id}))
def analytics_export(project_id):
    project = g.authz_obj

    stats = project_analytics(project.id)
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
                    headers={'Content-Disposition': f'attachment; filename=project-{project.id}-analytics.csv'})


@projects_bp.post('/<int:project_id>/access/<int:membership_id>')
@login_required
@require_org_admin(by_project(), abort_status(403))
def update_access(project_id, membership_id):
    project = g.authz_obj
    if not project.restricted:
        abort(400)
    member = OrgMember.query.filter_by(id=membership_id, org_id=project.org_id,
                                       role="Member").first_or_404()
    action = request.form.get("action")
    grant = db.session.get(ProjectGrant, (project.id, member.id))
    if action == "grant":
        if not grant:
            db.session.add(ProjectGrant(project_id=project.id, membership_id=member.id))
    elif action == "revoke":
        if grant:
            db.session.delete(grant)
            Task.query.filter_by(project_id=project.id, assigned_to=member.user_id).filter(
                Task.status != "Completed").update({Task.assigned_to: None})
    else:
        abort(400)
    db.session.commit()
    flash("Project access updated.", "success")
    return redirect(url_for("projects.dashboard", project_id=project.id))


@projects_bp.route('/<int:project_id>/plan', methods=['GET', 'POST'])
@login_required
def planning(project_id):
    from app.services.planning import number, save_plan, snapshot

    project = Project.query.get_or_404(project_id)
    roster = project_roster(project).options(joinedload(OrgMember.user)).all()
    member = next((m for m in roster if m.user_id == current_user.id), None)
    if not member:
        abort(404)
    admin = member.role == "Admin"
    sprint = number(request.args["sprint"]) if request.args.get("sprint") else None
    if request.method == "POST":
        if not admin:
            abort(403)
        save_plan(project_id, request.form)
        db.session.commit()
        flash("Project plan updated.", "success")
        if request.form.get("action") == "remove":
            sprint = None
        return redirect(url_for("projects.planning", project_id=project_id, sprint=sprint))
    return render_template("projects/plan.html", project=project, admin=admin,
                           **snapshot(project_id, roster, sprint))
