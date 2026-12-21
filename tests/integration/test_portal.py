import pytest
from flask_migrate import upgrade

from app.extensions import db
from app.models import ClientReport, Notification, Task
from tests.factories import login, two_org_world


@pytest.mark.parametrize("choice", ["Approved", "Changes requested"])
def test_private_review(migration_app, choice):
    app = migration_app
    with app.app_context():
        upgrade()
        ids = two_org_world()
    admin, member, client, other = [login(app.test_client(), name) for name in
                                     ("admin_a", "member_a", "nobody", "outsider")]
    manage = f"/portal/projects/{ids['project_a']}"
    data = dict(email="nobody@example.com", brand="Studio", accent="ocean",
                milestone="Delivery", summary="<script>Example</script>")
    assert other.post(manage, data=data).status_code == 404
    assert member.post(manage, data=data).status_code == 403
    assert admin.post(manage, data=data | {"accent": "bad"}).status_code == 400
    assert admin.post(manage, data=data).status_code == 302
    with app.app_context():
        item = ClientReport.query.one()
        path = "/portal/reports/" + item.id
        revoke = manage + "/" + item.id + "/revoke"
        assert Notification.query.filter_by(user_id=ids["nobody"], link=path).count() == 1
        db.session.get(Task, ids["task_a"]).status = "Completed"
        db.session.commit()
    assert app.test_client().get(path).status_code == 302
    assert client.get(manage).status_code == 404
    assert "Delivery" in client.get("/portal/").text
    report = client.get(path)
    assert report.cache_control.no_store and "0 of 1 tasks" in report.text
    assert "&lt;script&gt;" in report.text and "A project task" not in report.text
    assert client.post(path, data=dict(decision="Changes requested")).status_code == 400
    response = dict(decision=choice, feedback="Client response")
    for denied in (other, member, admin):
        assert denied.get(path).status_code == denied.post(path, data=response).status_code == 404
    assert client.post(path, data=response).status_code == 302
    assert client.post(path, data=response).status_code == 409
    assert "Client response" in admin.get(manage).text
    assert member.post(revoke).status_code == 403
    assert admin.post(revoke).status_code == 302
    assert client.get(path).status_code == client.post(path, data=response).status_code == 404
    assert "Delivery" not in client.get("/portal/").text
    assert "Client response" in admin.get(manage).text
