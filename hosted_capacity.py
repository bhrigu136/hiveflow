"""One bounded Render rehearsal. No endpoint accepts a test trigger."""
import os
import re
from datetime import datetime, timezone


HOST = "hiveflow-dev1-staging.onrender.com"
SLUG = "phase6-capacity-dec17d"
SERVICE = "srv-dchd73c9v7es73bkk0hg"


def check(ok, label):
    if not ok:
        raise RuntimeError(label)


def target():
    from staging import verify
    verify(os.environ)
    check(os.environ.get("RENDER_SERVICE_ID") == SERVICE and
          os.environ.get("RENDER_EXTERNAL_HOSTNAME") == HOST and
          os.environ.get("SUMMARIZER_ENGINE") == "extractive", "target")


def report(*parts):
    print("HF6END", *parts, flush=True)


def review_interrupted():
    from app.extensions import db
    from app.models import LoginSession, Meeting, Organization, Project, Task, TaskComment, User
    from staging_journey import inspect_marker
    inspect_marker()
    for suffix in ("d",):
        slug = SLUG[:-1] + suffix
        org = Organization.query.filter_by(slug=slug).one()
        project = Project.query.filter_by(org_id=org.id).one()
        users = [User.query.filter_by(username=f"{slug}{n}", email=f"{slug}{n}@example.invalid")
                 .one().id for n in range(50)]
        check(org.created_by == users[0], "ownership")
        tasks = Task.query.filter_by(project_id=project.id).order_by(Task.id).all()
        check([task.user_id for task in tasks] == users, "task roster")
        for n, task in enumerate(tasks):
            check(task.title == f"Probe {n}" or
                  re.fullmatch(rf"Probe (25|50)-{n}-[0-9]+", task.title), "task title")
        rows = TaskComment.query.filter(TaskComment.task_id.in_([t.id for t in tasks])).all()
        seen = set()
        for entry in rows:
            size, n, i = map(int, entry.content.removeprefix("Probe ").split("-"))
            check(size in (25, 50) and 0 <= n < size and i >= n and i % 5 == 4
                  and entry.task_id == tasks[n].id and entry.created_by == users[n], "comment")
            seen.add(entry.content)
        check(len(rows) == len(seen), "duplicate comment")
        check(Meeting.query.filter_by(org_id=org.id).one().intel_status == "ready", "notes")
        closed = LoginSession.query.filter(LoginSession.user_id.in_(users),
                                            LoginSession.revoked.is_(False)).update(
            dict(revoked=True, revoked_at=datetime.now(timezone.utc)), synchronize_session=False)
        report("checked", suffix, "tasks", len(tasks), "unique_comments", len(seen),
               "sessions", closed)
    db.session.commit()
    report("session cleanup committed")


def prepare(app):
    target()
    with app.app_context():
        review_interrupted()
