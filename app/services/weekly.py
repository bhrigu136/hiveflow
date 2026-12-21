"""Live, tenant-scoped summaries for team admins and client reports."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_

from app.extensions import db
from app.models import Project, Task, TaskComment


def weekly_summary(org_id, project_id=None, *, now=None, details=True):
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    today = now.date()
    start = datetime.combine(today - timedelta(days=6), datetime.min.time())
    previous = start - timedelta(days=7)
    scope = [Project.org_id == org_id]
    if project_id is not None:
        scope.append(Project.id == project_id)

    def recent(column):
        return column.between(start, now)

    done = Task.status == "Completed"
    active = or_(Task.status != "Completed", Task.status.is_(None))
    late = and_(active, Task.deadline < today)
    conditions = {
        "created": recent(Task.created_at),
        "finished": and_(done, recent(Task.completed_at)),
        "prior": and_(done, Task.completed_at >= previous, Task.completed_at < start),
        "open": active,
        "overdue": late,
        "unassigned": and_(late, Task.assigned_to.is_(None)),
        "due": and_(active, Task.deadline == today),
    }
    totals = db.session.query(*(
        func.count(Task.id).filter(condition).label(key) for key, condition in conditions.items()
    )).select_from(Task).join(Project, Task.project_id == Project.id).filter(*scope).one()._asdict()
    totals["comments"] = (db.session.query(func.count(TaskComment.id)).select_from(TaskComment)
                          .join(Task, TaskComment.task_id == Task.id)
                          .join(Project, Task.project_id == Project.id)
                          .filter(*scope, recent(TaskComment.created_at)).scalar())
    result = dict(start=start.date(), today=today, previous=previous.date(),
                  prior_end=start.date() - timedelta(days=1), **totals)
    if details:
        tasks = (db.session.query(Task.title, Task.deadline, Task.assigned_to, Task.completed_at,
                                  Project.id.label("project_id"), Project.name.label("project"))
                 .select_from(Task).join(Project, Task.project_id == Project.id).filter(*scope))
        result["late"] = tasks.filter(late).order_by(Task.deadline, Task.id).limit(5).all()
        result["recent"] = (tasks.filter(conditions["finished"])
                            .order_by(Task.completed_at.desc(), Task.id.desc()).limit(5).all())
    return result
