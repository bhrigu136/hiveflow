import csv
import io
from datetime import datetime, timedelta

from flask_migrate import upgrade

from app.extensions import db
from app.models import Organization, Project, Task, TaskComment, User
from app.services.weekly import weekly_summary
from tests.factories import login, make_project, make_task, two_org_world


def test_weekly_boundaries_and_isolation(migration_app):
    now = datetime(2026, 3, 2, 12)
    start = datetime(2026, 2, 24)
    with migration_app.app_context():
        upgrade()
        ids = two_org_world()
        owner = db.session.get(User, ids["admin_a"])
        project = db.session.get(Project, ids["project_a"])
        task = db.session.get(Task, ids["task_a"])
        task.created_at = start
        task.deadline = now.date()
        for index, stamp in enumerate((start, now, start - timedelta(seconds=1),
                                       start - timedelta(days=7), start - timedelta(days=8))):
            item = make_task(owner, project=project, title=f"Item {index}")
            item.created_at = stamp
            item.status = "Completed"
            item.completed_at = stamp
            item.deadline = start.date()
        for i in range(1, 7):
            late = make_task(owner, project=project, assigned_to=owner.id if i == 1 else None)
            late.deadline = now.date() - timedelta(days=i)
            late.created_at = start - timedelta(days=1)
        other = make_project(db.session.get(Organization, ids["org_b"]),
                             db.session.get(User, ids["outsider"]))
        foreign = make_task(owner, project=other)
        foreign.deadline = start.date()
        for target in (task, foreign):
            db.session.add(TaskComment(task_id=target.id, created_by=owner.id,
                                       content="Private notes", created_at=start))
        db.session.commit()
        stats = weekly_summary(ids["org_a"], now=now)
        assert (stats["created"], stats["finished"], stats["prior"], stats["comments"]) == (3, 2, 2, 1)
        assert (stats["open"], stats["due"], stats["overdue"], stats["unassigned"]) == (7, 1, 6, 5)
        assert [r.deadline for r in stats["late"]] == [
            now.date() - timedelta(days=i) for i in range(6, 1, -1)]
        assert [r.title for r in stats["recent"]] == ["Item 1", "Item 0"]
        recent = Task.query.filter_by(title="Item 1").one()
        recent.status = "Working"
        recent.completed_at = None
        db.session.commit()
        assert weekly_summary(ids["org_a"], now=now)["finished"] == 1


def test_weekly_access_and_export(app):
    with app.app_context():
        ids = two_org_world()
        project = db.session.get(Project, ids["project_a"])
        project.name = "=1+1"
        extra = make_project(db.session.get(Organization, ids["org_a"]),
                             db.session.get(User, ids["admin_a"]), "Private client")
        make_task(db.session.get(User, ids["admin_a"]), project=extra)
        other = make_project(db.session.get(Organization, ids["org_b"]),
                             db.session.get(User, ids["outsider"]))
        db.session.commit()
        foreign = other.id
    path = "/orgs/org-a/weekly"
    query = "?project=" + str(ids["project_a"])
    export = path + ".csv"
    for username in (None, "member_a", "outsider"):
        client = app.test_client()
        if username:
            login(client, username)
        for url in (path, export + query):
            result = client.get(url)
            assert result.status_code in (302, 403, 404)
            assert "Private client" not in result.text
    client = login(app.test_client(), "admin_a")
    assert client.get(export).status_code == 400
    for url in (path, export):
        for suffix in (f"?project={foreign}", "?project=x", query + "&project=1"):
            assert client.get(url + suffix).status_code == 404
    assert "Download client CSV" not in client.get(path).text
    report = client.get(path + query)
    assert report.status_code == 200 and report.cache_control.no_store
    assert export + query in report.text
    response = client.get(export + query)
    assert response.status_code == 200 and response.mimetype == "text/csv"
    assert response.cache_control.private and response.cache_control.no_store
    assert "attachment;" in response.headers["Content-Disposition"]
    rows = dict(csv.reader(io.StringIO(response.text)))
    assert rows["Project"] == "'=1+1"
    assert rows["Open now"] == "1"
    for text in ("Private client", "A project task", "admin_a", "member_a", "ORGA"):
        assert text not in response.text
    empty = login(app.test_client(), "outsider").get("/orgs/org-b/weekly")
    assert "No overdue tasks." in empty.text
    assert "No tasks completed this period." in empty.text
