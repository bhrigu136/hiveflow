from datetime import datetime, timedelta, timezone

from flask_migrate import upgrade

from app.extensions import db
from app.models import Discussion, Notification, OrgMember, Task, TaskComment
from tests.factories import login, two_org_world


def test_inbox_deadlines_and_preferences(migration_app):
    app = migration_app
    with app.app_context():
        upgrade()
        ids = two_org_world()
        today = datetime.now(timezone.utc).date()
        task = db.session.get(Task, ids["task_a"])
        task.assigned_to = ids["member_a"]
        task.deadline = today - timedelta(days=1)
        db.session.get(Task, ids["personal_a"]).deadline = today
        for title, offset, status in [("Today item", 0, "Working"), ("Later item", 4, "Pending"),
                                      ("Done item", -1, "Completed")]:
            db.session.add(Task(title=title, user_id=ids["member_a"], status=status,
                                deadline=today + timedelta(days=offset)))
        db.session.commit()
    path = "/notifications/"
    assert app.test_client().get(path).status_code == 302
    client = login(app.test_client(), "member_a")
    result = client.get(path)
    assert result.status_code == 200 and result.cache_control.no_store
    assert "Today item" in result.text and "A project task" in result.text
    assert "Later item" not in result.text and "Done item" not in result.text
    assert "A personal task" not in result.text and "Overdue" in result.text
    prefs = path + "preferences"
    assert client.post(prefs, data={"days": "100", "view": "all"}).status_code == 400
    assert client.post(prefs, data={"days": "7", "view": "unread"}).status_code == 302
    body = client.get(path).text
    assert "Later item" in body and "No unread updates." in body
    with app.app_context():
        OrgMember.query.filter_by(user_id=ids["member_a"]).delete()
        db.session.commit()
    assert "A project task" not in client.get(path).text
    client.post(prefs, data={"days": "off", "view": "all"})
    assert "Today item" not in client.get(path).text
    assert "Today item" in login(app.test_client(), "member_a").get(path).text


def test_announcement_and_timeline(migration_app):
    app = migration_app
    with app.app_context():
        upgrade()
        ids = two_org_world()
        db.session.add(TaskComment(task_id=ids["task_a"], created_by=ids["member_a"],
                                   content="Confidential comment text"))
        db.session.commit()
    project = f"/notifications/projects/{ids['project_a']}"
    path = project + "/activity"
    post = project + "/announce"
    data = {"title": "Review <script>", "body": "Sample update"}
    outsider = login(app.test_client(), "outsider")
    assert outsider.get(path).status_code == outsider.post(post, data=data).status_code == 404
    member = login(app.test_client(), "member_a")
    assert member.post(post, data=data).status_code == 403
    admin = login(app.test_client(), "admin_a")
    assert admin.post(post, data={"title": " ", "body": "Hi"}).status_code == 400
    assert admin.post(post, data={"title": "Hi", "body": "x"*2001}).status_code == 400
    target = admin.post(post, data=data)
    assert target.status_code == 302
    timeline = member.get(path)
    assert timeline.cache_control.no_store and "Review &lt;script&gt;" in timeline.text
    assert "Task comment" in timeline.text and "A project task" in timeline.text
    assert "Post announcement" not in timeline.text and "A personal task" not in timeline.text
    assert "Confidential comment text" not in timeline.text
    with app.app_context():
        assert Discussion.query.filter_by(content="Sample update").count() == 1
        notice = Notification.query.filter_by(link=target.location).one()
        assert notice.user_id == ids["member_a"]
        nid = notice.id
    read = f"/notifications/read/{nid}"
    assert outsider.post(read).location == "/"
    assert "Team announcement" in member.get("/notifications/?view=unread").text
    assert member.post(read).location == target.location
    assert "Sample update" in member.get(target.location).text
    assert "No unread updates." in member.get("/notifications/?view=unread").text


def test_inbox_paging_and_read_all(app):
    with app.app_context():
        ids = two_org_world()
        for i in range(22):
            db.session.add(Notification(user_id=ids["admin_a"], message=f"Notice {i:02}"))
        db.session.add(Notification(user_id=ids["outsider"], message="Other account"))
        db.session.commit()
    client = login(app.test_client(), "admin_a")
    first = client.get("/notifications/").text
    assert "Older" in first and "Notice 00" not in first and "Other account" not in first
    assert "Notice 00" in client.get("/notifications/?page=2").text
    assert client.post("/notifications/read-all?next=//elsewhere.test").location == "/"
    with app.app_context():
        assert Notification.query.filter_by(is_read=False).one().user_id == ids["outsider"]
