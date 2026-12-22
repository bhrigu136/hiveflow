from datetime import date

from app.extensions import db
from app.models import Project, Task, Notification
from tests.factories import make_org, make_user, add_member, login


def test_restricted_board_in_shared_org(app, client, make_client):
    with app.app_context():
        owner = make_user("boss")
        dev = make_user("bankdev")
        peer = make_user("erpdev")
        org = make_org("Studio", owner)
        selected = add_member(org, dev).id
        add_member(org, peer)
        other = add_member(make_org("Second", owner), peer).id
        peer_id, dev_id = peer.id, dev.id
        db.session.commit()
    admin = login(client, "boss")
    allowed = login(make_client(), "bankdev")
    denied = login(make_client(), "erpdev")
    create = "/projects/studio/create"
    assert "Restricted project" in admin.get(create).text
    form = dict(name="BankingOnly", visibility="restricted", members=str(other))
    assert admin.post(create, data=form).status_code == 400
    form["members"] = str(selected)
    assert admin.post(create, data=form).status_code == 302
    with app.app_context():
        pid = Project.query.filter_by(name="BankingOnly").one().id
    board = f"/projects/{pid}"
    assert "BankingOnly" in allowed.get(board).text
    assert "BankingOnly" in admin.get("/orgs/studio").text
    assert "BankingOnly" not in denied.get("/orgs/studio").text
    assert denied.get(board).status_code == 404
    assert denied.get(board + "/github").status_code == 403
    assert denied.get("/notifications" + board + "/activity").status_code == 404
    assert denied.post("/api/realtime/auth", data=dict(
        channel_name=f"private-project-{pid}", socket_id="123.456")).status_code == 403
    admin.post(board + "/task/add", data=dict(title="Forbidden", assigned_to=peer_id))
    denied.post(board + "/task/add", data=dict(title="NotAllowed"))
    admin.post(board + "/task/add", data=dict(title="PrivateTask", assigned_to=dev_id))
    admin.post(board + "/discussions/create", data=dict(title="Internal", content="Notes"))
    with app.app_context():
        task = Task.query.filter_by(project_id=pid).one()
        assert task.title == "PrivateTask"
        task.deadline = date(2030, 1, 15)
        task_id = task.id
        db.session.commit()
        assert not Notification.query.filter_by(user_id=peer_id).count()
    assert denied.post(f"/toggle/{task_id}").status_code == 403
    assert "PrivateTask" in allowed.get("/calendar?month=2030-01").text
    assert "PrivateTask" not in denied.get("/calendar?month=2030-01").text
    access = f"{board}/access/{selected}"
    assert allowed.post(access, data={"action":"revoke"}).status_code == 403
    assert admin.post(f"{board}/access/{other}", data={"action":"grant"}).status_code == 404
    assert "Manage project access" in admin.get(board).text
    assert admin.post(access, data={"action":"revoke"}).status_code == 302
    assert allowed.get(board).status_code == 404
    assert "PrivateTask" not in allowed.get("/calendar?month=2030-01").text
    assert "BankingOnly" not in allowed.get("/orgs/studio").text
    with app.app_context():
        assert db.session.get(Task, task_id).assigned_to is None
    assert admin.post(access, data={"action":"grant"}).status_code == 302
    assert "PrivateTask" in allowed.get(board).text
