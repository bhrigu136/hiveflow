# Flask-ToDo_App\app\routes\tasks.py

from app.authz import project_roster
from app.output_safety import local_path
from app.output_safety import csv_text
from flask import current_app, Blueprint, render_template, request, redirect, url_for, flash, Response, abort
from flask_login import login_required, current_user
from datetime import datetime, time, timedelta, date, timezone
from sqlalchemy import or_
from app.extensions import db
from app.models import Task, Project, OrgMember
from app.utils import notify_project_user
from app.google_calendar import build_calendar_service

import csv
import io


tasks_bp = Blueprint('tasks', __name__)


# VIEW TASKS
def _query_personal_tasks(user_id, status_filter, priority_filter, search, selected_date, today):
    """Build and run the filtered personal-task query for the task list view.

    Personal tasks only (project tasks live on their board). Extracted verbatim
    from view_tasks. ``selected_date`` of None is the 'all' view; when it equals
    ``today`` the query also surfaces undated tasks so they don't get lost.
    """
    query = Task.query.filter_by(user_id=user_id).filter(Task.project_id.is_(None))

    if status_filter == 'all':
        # The main workspace is intentionally focused on open work. Completed
        # tasks remain available in the archive rather than crowding this view.
        query = query.filter(Task.status != 'Completed')
    else:
        query = query.filter_by(status=status_filter)

    if priority_filter != 'all':
        query = query.filter_by(priority=priority_filter)

    if search:
        query = query.filter(Task.title.ilike(f'%{search}%'))

    if selected_date is not None:
        if selected_date == today:
            query = query.filter(or_(Task.deadline == selected_date, Task.deadline.is_(None)))
        else:
            query = query.filter(Task.deadline == selected_date)

    return query.order_by(
        Task.deadline.desc(),
        Task.time_slot.desc(),
        Task.created_at.desc()
    ).all()


def _task_stats(tasks):
    """Summary counts for the currently-visible task set. Extracted from
    view_tasks; completion_pct truncates like int(), matching the original."""
    total = len(tasks)
    completed = sum(1 for t in tasks if t.status == 'Completed')
    return {
        'total_count': total,
        'pending_count': sum(1 for t in tasks if t.status == 'Pending'),
        'working_count': sum(1 for t in tasks if t.status == 'Working'),
        'completed_count': completed,
        'completion_pct': int((completed / total) * 100) if total else 0,
    }


def _setup_progress():
    """Check real account activity independently of the current date and filters."""
    from app.tracker_models import GrowthPlan

    uid = current_user.id
    return db.session.query(
        db.session.query(Task.id).filter_by(user_id=uid, project_id=None).exists().label("personal"),
        db.session.query(GrowthPlan.id).filter_by(user_id=uid, is_active=True).exists().label("plan"),
        db.session.query(OrgMember.id).filter_by(user_id=uid).exists().label("team"),
    ).one()


@tasks_bp.route('/home')
@login_required
def home():
    """Central Home Dashboard for easy access to tasks, study planner, and teams."""
    today = date.today()
    # Personal tasks today
    today_tasks = _query_personal_tasks(current_user.id, 'all', 'all', '', today, today)
    completed_today = _query_personal_tasks(current_user.id, 'Completed', 'all', '', today, today)
    stats = _task_stats(today_tasks + completed_today)

    # Active Growth Plan / Study Planner info
    from app.tracker_models import GrowthPlan, DailyLog
    active_plan = GrowthPlan.query.filter_by(user_id=current_user.id, is_active=True).order_by(GrowthPlan.created_at.desc()).first()
    plan_info = None
    if active_plan:
        days_elapsed = (today - active_plan.start_date).days + 1
        active_day_num = max(1, min(days_elapsed, active_plan.duration_days))
        today_log = DailyLog.query.filter_by(plan_id=active_plan.id, date=today).first()
        today_log_pct = today_log.completion_pct if today_log else 0

        exam_name = active_plan.config.get('exam_name', 'Target Exam / Goal')
        exam_date_str = active_plan.config.get('exam_date')
        days_to_exam = None
        if exam_date_str:
            try:
                exam_dt = datetime.strptime(exam_date_str, '%Y-%m-%d').date()
                days_to_exam = (exam_dt - today).days
            except ValueError:
                pass

        plan_info = {
            'plan': active_plan,
            'day_num': active_day_num,
            'today_pct': today_log_pct,
            'exam_name': exam_name,
            'days_to_exam': days_to_exam,
            'study_tasks_count': len(today_log.study_tasks) if today_log else 0,
            'today_log': today_log,
        }

    # Upcoming meetings for user
    from app.models import Meeting, MeetingAttendee
    upcoming_meetings = Meeting.query.join(MeetingAttendee).filter(
        MeetingAttendee.user_id == current_user.id,
        Meeting.scheduled_for >= datetime.combine(today, time.min)
    ).order_by(Meeting.scheduled_for.asc()).limit(3).all()

    # User's org count
    orgs_count = OrgMember.query.filter_by(user_id=current_user.id).count()

    hour = datetime.now().hour
    if 5 <= hour < 12:
        greeting = "Good morning"
    elif 12 <= hour < 17:
        greeting = "Good afternoon"
    else:
        greeting = "Good evening"

    return render_template(
        'home.html',
        setup=_setup_progress(),
        today=today,
        greeting=greeting,
        today_tasks=today_tasks[:6],
        stats=stats,
        plan_info=plan_info,
        upcoming_meetings=upcoming_meetings,
        orgs_count=orgs_count,
    )


@tasks_bp.route('/')
def landing():
    if current_user.is_authenticated:
        return view_tasks()
    return render_template('landing.html', demo_only=False)


@tasks_bp.get('/demo')
def demo():
    return render_template('landing.html', demo_only=True)


@tasks_bp.get('/examples')
def examples():
    return render_template('landing.html', demo_only=True, pitch=True)


@tasks_bp.get('/pricing', defaults={'page': 'pricing'})
@tasks_bp.get('/contact', defaults={'page': 'contact'})
@tasks_bp.get('/guide', defaults={'page': 'guide'})
def clients(page):
    return render_template('clients.html', page=page)


@tasks_bp.route('/tasks')
@login_required
def view_tasks():
    # If navigating to root '/' with no search/filter params, redirect to Home dashboard
    if request.path == '/' and not request.args:
        return redirect(url_for('tasks.home'))

    status_filter = request.args.get('status', 'all')
    priority_filter = request.args.get('priority', 'all')
    search = request.args.get('q', '').strip()
    date_filter_raw = request.args.get('date', '').strip()

    today = date.today()
    show_all = date_filter_raw == 'all'
    selected_date = None

    if not show_all:
        if date_filter_raw:
            try:
                selected_date = datetime.strptime(date_filter_raw, "%Y-%m-%d").date()
            except ValueError:
                selected_date = today
        else:
            # Default view = today only
            selected_date = today

    # Personal view: only personal tasks. Project tasks live on their project board.
    tasks = _query_personal_tasks(
        current_user.id, status_filter, priority_filter, search, selected_date, today)

    # Stats for the workspace summary — include completed tasks in scope so progress is accurate
    if status_filter == 'all':
        completed_tasks = _query_personal_tasks(
            current_user.id, 'Completed', priority_filter, search, selected_date, today)
        stats = _task_stats(tasks + completed_tasks)
    else:
        stats = _task_stats(tasks)

    # Build prev/next dates and a friendly label for the day-navigation bar
    prev_date = (selected_date - timedelta(days=1)).isoformat() if selected_date else None
    next_date = (selected_date + timedelta(days=1)).isoformat() if selected_date else None

    if show_all:
        day_label = "All Tasks"
    elif selected_date == today:
        day_label = "Today"
    elif selected_date == today - timedelta(days=1):
        day_label = "Yesterday"
    elif selected_date == today + timedelta(days=1):
        day_label = "Tomorrow"
    else:
        day_label = selected_date.strftime('%A, %b %d, %Y')

    # Persist active filters on the day-nav links
    nav_args = {}
    if status_filter != 'all':
        nav_args['status'] = status_filter
    if priority_filter != 'all':
        nav_args['priority'] = priority_filter
    if search:
        nav_args['q'] = search

    return render_template(
        'tasks.html',
        setup=_setup_progress(),
        tasks=tasks,
        status_filter=status_filter,
        priority_filter=priority_filter,
        search=search,
        date_filter=selected_date.isoformat() if selected_date else '',
        selected_date=selected_date,
        show_all=show_all,
        is_today=(selected_date == today),
        prev_date=prev_date,
        next_date=next_date,
        day_label=day_label,
        nav_args=nav_args,
        total_count=stats['total_count'],
        pending_count=stats['pending_count'],
        working_count=stats['working_count'],
        completed_count=stats['completed_count'],
        completion_pct=stats['completion_pct'],
    )



# ADD TASK

@tasks_bp.route('/add', methods=['POST'])
@login_required
def add_task():
    title = request.form.get('title', '').strip()
    description = request.form.get('description', '').strip()
    priority = request.form.get('priority', 'Medium')
    category = request.form.get('category', '').strip()
    deadline_str = request.form.get('deadline', '').strip()
    time_str = request.form.get('time_slot', '').strip()

    if not title:
        flash('Task title cannot be empty.', 'danger')
        return redirect(url_for('tasks.view_tasks'))

    if len(title) > 100:
        flash('Task title must be 100 characters or less.', 'danger')
        return redirect(url_for('tasks.view_tasks'))


    # DEADLINE PARSING (DATE)

    deadline = None
    if deadline_str:
        try:
            deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        except ValueError:
            flash('Invalid date format for deadline.', 'danger')
            return redirect(url_for('tasks.view_tasks'))


    # TIME SLOT PARSING (TIME)

    time_slot = None
    if time_str:
        try:
            time_slot = datetime.strptime(time_str, "%H:%M").time()
        except ValueError:
            flash('Invalid time format.', 'danger')
            return redirect(url_for('tasks.view_tasks'))


    # COMBINE DATE + TIME

    deadline_datetime = None
    if deadline and time_slot:
        deadline_datetime = datetime.combine(deadline, time_slot)
    elif deadline:
        # Default reminder time if user gives only date
        deadline_datetime = datetime.combine(deadline, time(9, 0))

    # (IMPORTANT)
    # We are NOT storing deadline_datetime yet.
    # This will be used for Google Calendar in next step.


    # CREATE TASK

    task = Task(
        title=title,
        description=description if description else None,
        priority=priority,
        category=category[:50] or None,
        deadline=deadline,
        time_slot=time_slot,
        user_id=current_user.id
    )

    db.session.add(task)
    db.session.commit()

    # CREATE GOOGLE CALENDAR EVENT (IF CONNECTED)
    _create_task_calendar_event(task, deadline_datetime)

    flash('Task added successfully!', 'success')
    return redirect(url_for('tasks.view_tasks'))


# Authorization helper for tasks that may belong to a project (org-scoped).
# action: 'status' (toggle), 'edit', or 'delete'.
def _authorize_task(task_id, action):
    task = Task.query.options(db.joinedload(Task.project)).filter_by(id=task_id).first_or_404()

    def _deny(reason, status=403):
        current_app.logger.warning("task_access_denied action=%s status=%s", action, status)
        abort(status)

    # Personal task (not part of a project) — owner only, same as before.
    if not task.project_id:
        if task.user_id != current_user.id:
            _deny("personal task not owned by user", 404)
        return task

    # Project task — check org membership and role.
    project = task.project
    if not project:
        _deny("project missing", 404)

    membership = project_roster(project).filter_by(
        org_id=project.org_id, user_id=current_user.id
    ).first()
    if not membership:
        _deny(f"user not a member of org {project.org_id}")

    is_admin = membership.role == 'Admin'

    if action == 'status':
        # Admin can toggle anything; a regular member can toggle only tasks assigned to them.
        if is_admin or task.assigned_to == current_user.id:
            return task
        _deny("not admin and not assignee")

    # 'edit' and 'delete' — admin only.
    if is_admin:
        return task
    _deny("not admin")


def _notify_task_edit(task, prev_assigned_to, prev_status):
    """Notify the relevant people about a project-task edit.

    Extracted verbatim from edit_task. Only project tasks notify. A status
    change gets a tailored message; anything else is a generic 'edited'. The
    actor is never notified. Does not commit — the caller owns the transaction.
    """
    if not task.project_id:
        return

    actor_name = current_user.name or current_user.username
    link = url_for('projects.dashboard', project_id=task.project_id)
    notified = {current_user.id}

    # 1. If the assignee changed, ping the new assignee specifically
    if task.assigned_to and task.assigned_to != prev_assigned_to and task.assigned_to not in notified:
        notify_project_user(task.project,
            task.assigned_to,
            f"{actor_name} assigned you the task '{task.title}'",
            link,
        )
        notified.add(task.assigned_to)

    # 2. Notify existing audience (creator + current assignee) about the edit
    if task.status != prev_status:
        message_template = f"{actor_name} moved '{task.title}' to {task.status}"
    else:
        message_template = f"{actor_name} edited the task '{task.title}'"

    if task.assigned_to and task.assigned_to not in notified:
        notify_project_user(task.project, task.assigned_to, message_template, link)
        notified.add(task.assigned_to)
    if task.created_by and task.created_by not in notified:
        notify_project_user(task.project, task.created_by, message_template, link)


def _update_task_calendar_event(task, deadline, time_slot):
    """Patch the task's Google Calendar event after an edit, if one exists.

    Extracted verbatim from edit_task. Best-effort: runs only when the task has
    a synced event, the user is connected to Google, and a date/time was given;
    a Google failure is logged and never blocks the edit.
    """
    if not (
        task.google_event_id
        and current_user.google_access_token
        and current_user.google_refresh_token
        and (deadline or time_slot)
    ):
        return

    try:
        # Rebuild datetime
        deadline_datetime = None
        if deadline and time_slot:
            deadline_datetime = datetime.combine(deadline, time_slot)
        elif deadline:
            deadline_datetime = datetime.combine(deadline, time(9, 0))

        if deadline_datetime:
            service = build_calendar_service(current_user)

            updated_event = {
                "summary": f"To-Do: {task.title}",
                "description": f"Priority: {task.priority}",
                "start": {
                    "dateTime": deadline_datetime.isoformat(),
                    "timeZone": "Asia/Kolkata",
                },
                "end": {
                    "dateTime": (deadline_datetime + timedelta(minutes=30)).isoformat(),
                    "timeZone": "Asia/Kolkata",
                },
            }

            service.events().patch(
                calendarId="primary",
                eventId=task.google_event_id,
                body=updated_event
            ).execute()

    except Exception as e:
        # Never block user edit for Google failures
        current_app.logger.warning("calendar_task failed %s", type(e).__name__)


def _create_task_calendar_event(task, deadline_datetime):
    """Create a Google Calendar event for a newly-added task, if connected.

    Extracted verbatim from add_task. Best-effort: runs only when a deadline
    datetime exists and the user is connected to Google; a failure is logged and
    never blocks task creation. Persists the created event id on the task.
    """
    if not (
        deadline_datetime
        and current_user.google_access_token
        and current_user.google_refresh_token
    ):
        return

    try:
        service = build_calendar_service(current_user)

        event = {
            "summary": f"To-Do: {task.title}",
            "description": f"Priority: {task.priority}",
            "start": {
                "dateTime": deadline_datetime.isoformat(),
                "timeZone": "Asia/Kolkata",
            },
            "end": {
                "dateTime": (deadline_datetime + timedelta(minutes=30)).isoformat(),
                "timeZone": "Asia/Kolkata",
            },
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "email", "minutes": 60},
                    {"method": "popup", "minutes": 10},
                ],
            },
        }

        created_event = service.events().insert(
            calendarId="primary",
            body=event
        ).execute()

        task.google_event_id = created_event.get("id")
        db.session.commit()

    except Exception as e:
        # Do NOT crash app for calendar failures
        current_app.logger.warning("calendar_task failed %s", type(e).__name__)


def _delete_task_calendar_event(task):
    """Delete the task's Google Calendar event, if one exists.

    Extracted verbatim from delete_task. Best-effort: a Google failure never
    blocks deletion.
    """
    if not (
        task.google_event_id
        and current_user.google_access_token
        and current_user.google_refresh_token
    ):
        return

    try:
        service = build_calendar_service(current_user)

        service.events().delete(
            calendarId="primary",
            eventId=task.google_event_id
        ).execute()

    except Exception as e:
        # Never block deletion if Google fails
        current_app.logger.warning("calendar_task failed %s", type(e).__name__)


# EDIT TASK
@tasks_bp.route('/edit/<int:task_id>', methods=['POST'])
@login_required
def edit_task(task_id):
    task = _authorize_task(task_id, 'edit')

    title = request.form.get('title', '').strip()
    description = request.form.get('description', '').strip()
    priority = request.form.get('priority', 'Medium')
    category = request.form.get('category', '').strip()
    deadline_str = request.form.get('deadline', '').strip()
    time_str = request.form.get('time_slot', '').strip()
    status = request.form.get('status', '').strip()
    assigned_to_raw = request.form.get('assigned_to', None)
    next_url = local_path(request.form.get('next'))

    fallback_redirect = next_url or url_for('tasks.view_tasks')

    if not title:
        flash("Task title cannot be empty.", "danger")
        return redirect(fallback_redirect)

    if len(title) > 100:
        flash("Task title must be 100 characters or less.", "danger")
        return redirect(fallback_redirect)


    # PARSE DATE
    deadline = None
    if deadline_str:
        try:
            deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        except ValueError:
            flash("Invalid date format.", "danger")
            return redirect(fallback_redirect)

    # PARSE TIME
    time_slot = None
    if time_str:
        try:
            time_slot = datetime.strptime(time_str, "%H:%M").time()
        except ValueError:
            flash("Invalid time format.", "danger")
            return redirect(fallback_redirect)


    # VALIDATE ASSIGNEE
    # Done before any field is mutated: an invalid assignment must not leave the
    # task half-updated in the session, which the after-request activity logger
    # would then commit.
    #
    # The assignee must belong to the organization that owns this task's project.
    # Without this check any user id could be submitted, handing someone in an
    # unrelated organization a task that then renders on their calendar and
    # notifies them — see projects.add_task, which has always validated this.
    assignment_requested = False
    validated_assigned_to = None
    if task.project_id and assigned_to_raw is not None:
        assignment_requested = True
        cleaned = assigned_to_raw.strip()
        if cleaned:
            try:
                assigned_id = int(cleaned)
            except ValueError:
                flash('Invalid assignment.', 'danger')
                return redirect(fallback_redirect)

            project = Project.query.get(task.project_id)
            if not project or not project_roster(project).filter_by(
                org_id=project.org_id, user_id=assigned_id
            ).first():
                flash('You can only assign tasks to members of this organization.', 'danger')
                return redirect(fallback_redirect)

            validated_assigned_to = assigned_id

    # Snapshot prior state so we can detect what actually changed and notify accordingly
    prev_assigned_to = task.assigned_to
    prev_status = task.status

    # UPDATE TASK

    task.title = title
    task.description = description if description else None
    task.priority = priority
    task.category = category[:50] or None
    task.deadline = deadline
    task.time_slot = time_slot

    # Project-task fields — only meaningful when this is a project task
    if task.project_id:
        if status in ('Pending', 'Working', 'Completed'):
            _set_status(task, status)
        if assignment_requested:
            task.assigned_to = validated_assigned_to

    # Notify the relevant people about the edit (project tasks only).
    _notify_task_edit(task, prev_assigned_to, prev_status)

    db.session.commit()

    # UPDATE GOOGLE CALENDAR EVENT (IF EXISTS)
    if deadline or time_slot:
        _update_task_calendar_event(task, deadline, time_slot)

    flash("Task updated successfully.", "success")
    return redirect(fallback_redirect)



def _set_status(task, new_status):
    """Set a task's status and keep `completed_at` in sync (set on first
    completion, cleared if the task is reopened)."""
    if task.project_id:
        from app.services.planning import validate_transition
        validate_transition(task, new_status)
    task.status = new_status
    if new_status == 'Completed':
        if task.completed_at is None:
            task.completed_at = datetime.now(timezone.utc)
    else:
        task.completed_at = None


# TOGGLE TASK STATUS
@tasks_bp.route('/toggle/<int:task_id>', methods=['POST'])
@login_required
def toggle_status(task_id):
    task = _authorize_task(task_id, 'status')

    if task.status == 'Pending':
        _set_status(task, 'Working')
    elif task.status == 'Working':
        _set_status(task, 'Completed')
    else:
        _set_status(task, 'Pending')

    # Notify the task creator and assignee (excluding the person doing the toggle).
    # Only fires for project tasks — personal tasks have no audience.
    if task.project_id:
        actor_name = current_user.name or current_user.username
        link = url_for('projects.dashboard', project_id=task.project_id)
        notified = {current_user.id}
        if task.assigned_to and task.assigned_to not in notified:
            notify_project_user(task.project,
                task.assigned_to,
                f"{actor_name} moved '{task.title}' to {task.status}",
                link,
            )
            notified.add(task.assigned_to)
        if task.created_by and task.created_by not in notified:
            notify_project_user(task.project,
                task.created_by,
                f"{actor_name} moved your task '{task.title}' to {task.status}",
                link,
            )

    db.session.commit()
    next_url = local_path(request.form.get('next'))
    return redirect(next_url or url_for('tasks.view_tasks'))


@tasks_bp.route('/complete/<int:task_id>', methods=['POST'])
@login_required
def mark_complete(task_id):
    task = _authorize_task(task_id, 'status')
    _set_status(task, 'Completed')
    db.session.commit()
    return redirect(local_path(request.form.get('next')) or url_for('tasks.view_tasks'))


@tasks_bp.route('/complete-all', methods=['POST'])
@login_required
def complete_all():
    """Complete all open personal tasks without touching project work."""
    tasks = Task.query.filter_by(user_id=current_user.id).filter(
        Task.project_id.is_(None), Task.status != 'Completed'
    ).all()
    for task in tasks:
        _set_status(task, 'Completed')
    db.session.commit()
    flash(f'Marked {len(tasks)} task(s) complete.', 'success')
    return redirect(url_for('tasks.view_tasks'))


@tasks_bp.route('/clear-completed', methods=['POST'])
@login_required
def clear_completed():
    """Remove only completed personal tasks; project tasks are never deleted."""
    removed = Task.query.filter_by(user_id=current_user.id, status='Completed').filter(
        Task.project_id.is_(None)
    ).delete(synchronize_session=False)
    db.session.commit()
    flash(f'Cleared {removed} completed task(s).', 'info')
    return redirect(url_for('tasks.archive'))


@tasks_bp.route('/archive')
@login_required
def archive():
    """Completed personal tasks, grouped by their completion day."""
    completed_tasks = Task.query.filter_by(
        user_id=current_user.id, status='Completed'
    ).filter(Task.project_id.is_(None)).order_by(
        Task.completed_at.desc(), Task.created_at.desc()
    ).all()
    groups = {}
    for task in completed_tasks:
        completed_on = (task.completed_at or task.created_at).date()
        groups.setdefault(completed_on, []).append(task)
    return render_template('archive.html', archive_groups=groups)


# DELETE TASK

@tasks_bp.route('/delete/<int:task_id>', methods=['POST'])
@login_required
def delete_task(task_id):
    task = _authorize_task(task_id, 'delete')
    if task.project_id:
        from app.services.planning import remove_task_plan
        remove_task_plan(task)


    # DELETE GOOGLE CALENDAR EVENT (IF EXISTS)
    _delete_task_calendar_event(task)


    # DELETE LOCAL TASK




    db.session.delete(task)
    db.session.commit()

    flash('Task deleted.', 'info')
    next_url = local_path(request.form.get('next'))
    return redirect(next_url or url_for('tasks.view_tasks'))



# CLEAR ALL TASKS

@tasks_bp.route('/clear', methods=['POST'])
@login_required
def clear_tasks():
    # Only clear personal tasks; never wipe project tasks the user is involved in.
    Task.query.filter_by(user_id=current_user.id).filter(Task.project_id.is_(None)).delete(synchronize_session=False)
    db.session.commit()
    flash('All your tasks have been cleared.', 'info')
    return redirect(url_for('tasks.view_tasks'))


# -------------------------------------------------
# EXPORT TASKS AS CSV
# -------------------------------------------------
@tasks_bp.route('/export-csv')
@login_required
def export_csv():
    range_type = request.args.get('range', 'all')
    start_str = request.args.get('start', '').strip()
    end_str = request.args.get('end', '').strip()

    query = Task.query.filter_by(user_id=current_user.id).filter(Task.project_id.is_(None))

    today = date.today()

    if range_type == '7':
        since = today - timedelta(days=7)
        query = query.filter(Task.created_at >= datetime.combine(since, time(0, 0)))
    elif range_type == '15':
        since = today - timedelta(days=15)
        query = query.filter(Task.created_at >= datetime.combine(since, time(0, 0)))
    elif range_type == '30':
        since = today - timedelta(days=30)
        query = query.filter(Task.created_at >= datetime.combine(since, time(0, 0)))
    elif range_type == 'custom':
        try:
            if start_str:
                start_date = datetime.strptime(start_str, "%Y-%m-%d")
                query = query.filter(Task.created_at >= start_date)
            if end_str:
                end_date = datetime.strptime(end_str, "%Y-%m-%d")
                # Include the entire end day
                end_date = end_date.replace(hour=23, minute=59, second=59)
                query = query.filter(Task.created_at <= end_date)
        except ValueError:
            flash("Invalid date format for export.", "danger")
            return redirect(url_for('tasks.view_tasks'))

    tasks = query.order_by(Task.created_at.desc()).all()

    # Build CSV in memory
    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(['Title', 'Status', 'Priority', 'Deadline', 'Time', 'Created At'])

    for t in tasks:
        writer.writerow([
            csv_text(t.title),
            csv_text(t.status),
            csv_text(t.priority),
            t.deadline.strftime('%d %b %Y') if t.deadline else '',
            t.time_slot.strftime('%I:%M %p') if t.time_slot else '',
            t.created_at.strftime('%d %b %Y %I:%M %p') if t.created_at else '',
        ])

    output = si.getvalue()
    si.close()

    filename = f"tasks_export_{today.strftime('%Y%m%d')}.csv"

    return Response(
        output,
        mimetype='text/csv',
        headers={
            'Content-Disposition': f'attachment; filename={filename}'
        }
    )

@tasks_bp.route('/my-day', methods=['GET', 'POST'])
@login_required
def my_day():
    """Personal agenda. Team data and external calendars stay out of this view."""
    from collections import Counter

    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    today = now.date()
    raw = request.form.get('day') if request.method == 'POST' else request.args.get('day', today.isoformat())
    try:
        day = date.fromisoformat(raw or '')
    except ValueError:
        abort(400)

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        slot = request.form.get('time_slot', '')
        if not title or len(title) > 100:
            abort(400)
        try:
            when = datetime.strptime(slot, '%H:%M').time() if slot else None
        except ValueError:
            abort(400)
        db.session.add(Task(user_id=current_user.id, title=title, deadline=day, time_slot=when))
        db.session.commit()
        flash('Added to My Day and My Tasks.', 'success')
        return redirect(url_for('tasks.my_day', day=day.isoformat()))

    items = Task.query.filter_by(
        user_id=current_user.id, project_id=None, deadline=day
    ).order_by(Task.time_slot.is_(None), Task.time_slot, Task.id).all()
    counts = Counter(t.time_slot for t in items if t.time_slot and t.status != 'Completed')
    groups = {}
    upcoming = None
    for item in items:
        slot = item.time_slot
        if slot is None:
            label = 'Flexible'
        elif slot.hour < 12:
            label = 'Morning'
        elif slot.hour < 17:
            label = 'Afternoon'
        else:
            label = 'Evening'
        groups.setdefault(label, []).append(item)
        if (upcoming is None and slot and item.status != 'Completed'
                and day == today and slot >= now.time().replace(second=0, microsecond=0)):
            upcoming = item.id
    response = current_app.make_response(render_template(
        'my_day.html', day=day, today=today, items=items, counts=counts,
        groups=groups, upcoming=upcoming,
        done=sum(t.status == 'Completed' for t in items),
        previous=day - timedelta(days=1) if day > date.min else None,
        following=day + timedelta(days=1) if day < date.max else None,
    ))
    response.cache_control.no_store = True
    return response
