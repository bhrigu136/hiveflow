from datetime import datetime, timedelta, timezone

from flask_migrate import upgrade

from app.extensions import db
from app.models import Task
from tests.factories import login, two_org_world


def test_delivery_brief(migration_app):
    with migration_app.app_context():
        upgrade()
        ids = two_org_world()
        project = ids["project_a"]
        yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
        db.session.get(Task, ids["task_a"]).deadline = yesterday
        db.session.add(Task(title="Internal only", project_id=project, user_id=ids["admin_a"],
                            deadline=yesterday, status="Completed"))
        db.session.commit()
    path = f"/notifications/projects/{project}/brief"
    client = migration_app.test_client
    assert client().get(path).status_code == 302
    assert login(client(), "outsider").get(path).status_code == 404
    result = login(client(), "member_a").get(path)
    assert result.status_code == 200 and result.cache_control.no_store
    assert "1 of 2 tasks complete" in result.text and "1 overdue" in result.text
    assert "Internal only" not in result.text and "A project task" not in result.text
    assert "Customize client copy" not in result.text
    assert "Customize client copy" in login(client(), "admin_a").get(path).text
