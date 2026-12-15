"""Exercise real membership, board assignment, notifications and device state."""
import pytest
from flask_migrate import upgrade

from app.extensions import db
from app.models import LoginSession, Notification, Organization, OrgMember, Project, Task
from tests.factories import login, make_user

pytestmark = pytest.mark.integration


def test_join_assign_and_read_notifications(migration_app):
    with migration_app.app_context():
        upgrade()
        admin_id = make_user("owner").id
        member_id = make_user("joiner").id
        outside_id = make_user("outsider").id
        db.session.commit()

    admin = login(migration_app.test_client(), "owner")
    member = login(migration_app.test_client(), "joiner")
    assert admin.post("/orgs/create", data={"name": "Release Team"}).location == "/orgs/release-team"
    with migration_app.app_context():
        org = Organization.query.one()
        assert org.created_by == admin_id
        code = org.invite_code
        assert OrgMember.query.one().role == "Admin"

    assert member.post("/orgs/join", data={"invite_code": "invalid"}).location == "/orgs/"
    for _ in range(2):
        assert member.post("/orgs/join", data={"invite_code": code}).location == "/orgs/release-team"
    admin.post("/projects/release-team/create", data={"name": "Milestone"})
    with migration_app.app_context():
        assert OrgMember.query.count() == 2
        project_id = Project.query.one().id
    path = f"/projects/{project_id}/task/add"
    for invalid in ("", "x" * 101):
        admin.post(path, data={"title": invalid})
    for invalid in ("unknown", outside_id):
        admin.post(path, data={"title": "Bad assignment", "assigned_to": invalid})
    assert admin.post(path, data={"title": "Test release", "assigned_to": member_id}).location == (
        f"/projects/{project_id}"
    )
    with migration_app.app_context():
        task = Task.query.one()
        assert (task.title, task.assigned_to, task.status) == ("Test release", member_id, "Pending")
        alert = Notification.query.filter_by(user_id=member_id).filter(
            Notification.message.contains("Test release")).one()
        alert_id = alert.id
    admin.post(f"/notifications/read/{alert_id}")
    admin.post("/notifications/read-all")
    with migration_app.app_context():
        assert not db.session.get(Notification, alert_id).is_read
        assert Notification.query.filter_by(user_id=admin_id, is_read=False).count() == 0
    assert member.post(f"/notifications/read/{alert_id}").location == f"/projects/{project_id}"
    with migration_app.app_context():
        assert db.session.get(Notification, alert_id).is_read


@pytest.mark.security
def test_device_revocation_is_scoped_and_immediate(app):
    with app.app_context():
        owner_id = make_user("owner").id
        make_user("other")
        db.session.commit()
    owner = login(app.test_client(), "owner")
    second = login(app.test_client(), "owner")
    outside = login(app.test_client(), "other")
    with second.session_transaction() as state:
        token = state["login_session_token"]
    with app.app_context():
        row = LoginSession.query.filter_by(session_token=token).one()
        assert row.user_id == owner_id
        device_id = row.id
    outside.post(f"/auth/security/revoke/{device_id}")
    assert second.get("/auth/profile").status_code == 200
    owner.post("/auth/security/revoke-others")
    assert second.get("/auth/profile").status_code == 302
    assert owner.get("/auth/profile").status_code == 200
    assert outside.get("/auth/profile").status_code == 200
    with app.app_context():
        assert db.session.get(LoginSession, device_id).revoked
