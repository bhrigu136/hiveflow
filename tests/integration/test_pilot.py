from flask_migrate import upgrade

from app.extensions import db
from app.models import Task, TaskComment
from tests.factories import login, make_org, make_project, make_task, make_user, two_org_world


def test_pilot_tracks_one_handoff(migration_app):
    app = migration_app
    with app.app_context():
        upgrade()
        ids = two_org_world()
    client = login(app.test_client(), "member_a")
    path = "/orgs/org-a/pilot"

    def progress(expected):
        result = client.get(path)
        assert result.status_code == 200
        assert result.cache_control.private and result.cache_control.no_store
        assert f"{expected} of 6 steps complete" in result.text

    progress(3)
    with app.app_context():
        task = db.session.get(Task, ids["task_a"])
        task.assigned_to = ids["admin_a"]
        db.session.commit()
    progress(3)
    with app.app_context():
        task = db.session.get(Task, ids["task_a"])
        task.assigned_to = ids["member_a"]
        db.session.add(TaskComment(task_id=task.id, created_by=ids["admin_a"], content="Please check"))
        other = Task(title="Separate", user_id=ids["admin_a"], project_id=ids["project_a"],
                     assigned_to=ids["member_a"], status="Completed")
        db.session.add(other)
        db.session.commit()
    progress(4)
    with app.app_context():
        db.session.add(TaskComment(task_id=ids["task_a"], created_by=ids["member_a"], content="Done"))
        db.session.commit()
    progress(5)
    with app.app_context():
        task = db.session.get(Task, ids["task_a"])
        task.status = "Completed"
        db.session.commit()
    progress(6)
    assert "Pilot complete" in client.get(path).text
    with app.app_context():
        db.session.get(Task, ids["task_a"]).status = "Working"
        db.session.commit()
    progress(5)


def test_pilot_is_scoped_and_feedback_has_no_client_details(app):
    with app.app_context():
        ids = two_org_world()
        owner = make_user("solo")
        make_org("Solo", owner)
        from app.models import Organization, User
        org = db.session.get(Organization, ids["org_a"])
        admin = db.session.get(User, ids["admin_a"])
        extra = make_project(org, admin, name="Project Two")
        make_task(admin, project=extra, title="<script>unsafe()</script>")
        foreign = make_project(db.session.get(Organization, ids["org_b"]),
                               db.session.get(User, ids["outsider"]))
        db.session.commit()
        foreign_id = foreign.id
    path = "/orgs/org-a/pilot"
    assert app.test_client().get(path).status_code == 302
    assert login(app.test_client(), "outsider").get(path).status_code == 404
    client = login(app.test_client(), "member_a")
    assert client.get(f"{path}?project={foreign_id}").status_code == 404
    assert client.get(path + "?project=invalid").status_code == 404
    assert "&lt;script&gt;unsafe" in client.get(path).text
    selected = client.get(path + "?project=" + str(ids["project_a"])).text
    assert "A project task" in selected and "unsafe()" not in selected
    assert "ORGA" not in selected and "A personal task" not in selected
    assert "What was unclear" in client.get("/contact?pilot=yes").text
    assert "What was unclear" not in client.get("/contact").text
    solo = login(app.test_client(), "solo")
    assert "Get invitation" in solo.get("/orgs/solo/pilot").text
    assert "Create project" not in solo.get("/orgs/solo/pilot").text
