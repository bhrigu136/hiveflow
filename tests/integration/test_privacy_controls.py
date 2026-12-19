"""Regression checks for the Phase 3 permissions and privacy controls."""
import csv
from datetime import datetime
from io import StringIO
from unittest.mock import Mock

import pytest

from app.extensions import db
from app.models import FileAttachment, LoginSession, Meeting, OrgMember, Task, TranscriptSegment
from tests.factories import login, two_org_world

pytestmark = [pytest.mark.integration, pytest.mark.security]


@pytest.fixture
def team(app):
    with app.app_context():
        ids = two_org_world()
        meeting = Meeting(title="Review", org_id=ids["org_a"], created_by=ids["admin_a"],
                          scheduled_for=datetime(2026, 1, 1))
        db.session.add(meeting)
        db.session.commit()
        ids["meeting"] = meeting.id
    return ids


def test_channel_membership_and_removal(app, team, monkeypatch):
    pusher = Mock()
    pusher.authenticate.return_value = {"auth": "signed"}
    monkeypatch.setattr("app.routes.realtime.get_pusher", lambda: pusher)
    member = login(app.test_client(), "member_a")
    outsider = login(app.test_client(), "outsider")
    path = "/api/realtime/auth"
    for kind, key in [("meeting", "meeting"), ("project", "project_a")]:
        form = {"channel_name": f"private-{kind}-{team[key]}", "socket_id": "123.456"}
        assert outsider.post(path, data=form).status_code == 403
        assert member.post(path, data=form).json == {"auth": "signed"}
    assert member.post(path, data={**form, "channel_name": "project-1"}).status_code == 400
    assert member.post(path, data={**form, "socket_id": "bad"}).status_code == 400
    with app.app_context():
        OrgMember.query.filter_by(user_id=team["member_a"]).delete()
        db.session.commit()
    assert member.post(path, data=form).status_code == 403
    assert pusher.authenticate.call_count == 2


def test_attachment_receipt_and_permissions(app, team, monkeypatch):
    owner = login(app.test_client(), "admin_a")
    member = login(app.test_client(), "member_a")
    sign = "/api/files/sign-upload"
    register = "/api/files/register"
    scope = {"project_id": team["project_a"], "discussion_id": str(team["discussion_a"])}
    data = dict(**scope, filename="notes.txt", file_size=6, mime_type="text/plain")
    for invalid in [{"file_size": 0}, {"file_size": 10485761}, {"file_size": True},
                    {"filename": "x.html"}, {"mime_type": "image/svg+xml"}, {"project_id": "0"},
                    {"filename": "folder/note.txt"}, {"filename": "x\u202etxt.exe"},
                    {"filename": "launch.lnk"}, {"mime_type": "application/xml"}]:
        assert owner.post(sign, json={**data, **invalid}).status_code == 400
    assert member.post(sign, json=dict(filename="x", file_size=5,
                                       task_id=team["personal_a"])).status_code == 403
    assert owner.post(sign, json=dict(filename="x", file_size=5, task_id=team["personal_a"],
                                      project_id=team["project_a"])).status_code == 403
    grant = owner.post(sign, json=data).json
    assert "upload_url" not in grant
    headers = {"X-Upload-Receipt": grant["receipt"]}
    upload = dict(headers=headers, content_type="text/plain", data=b"secret")
    assert owner.post(register, json=scope).status_code == 400
    assert member.post(register, **upload).status_code == 403
    assert owner.post(register, headers={"X-Upload-Receipt": "invalid"}).status_code == 403
    assert owner.post(register, **dict(upload, data=b"short")).status_code == 400
    assert owner.post(register, **dict(upload, content_type="image/png")).status_code == 400
    response = owner.post(register, **upload)
    assert response.status_code == 200
    assert owner.post(register, **upload).status_code == 409
    link = response.json["file_url"]
    assert link.startswith("/api/files/")
    assert app.test_client().get(link).status_code == 302
    assert login(app.test_client(), "outsider").get(link).status_code == 403
    download = member.get(link)
    assert download.data == b"secret"
    assert "no-store" in download.headers["Cache-Control"]
    assert download.headers["Content-Disposition"].startswith("attachment")
    assert download.mimetype == "application/octet-stream"
    assert download.headers["X-Content-Type-Options"] == "nosniff"
    pending = member.post(sign, json=data).json["receipt"]
    with app.app_context():
        assert FileAttachment.query.one().discussion_id == team["discussion_a"]
        OrgMember.query.filter_by(user_id=team["member_a"]).delete()
        db.session.commit()
    assert member.get(link).status_code == 403
    revoked = dict(upload, headers={"X-Upload-Receipt": pending})
    assert member.post(register, **revoked).status_code == 403
    monkeypatch.setattr("app.routes.files.TOTAL_BYTES", 10)
    headers["X-Upload-Receipt"] = owner.post(sign, json=data).json["receipt"]
    assert owner.post(register, **upload).status_code == 507


def test_notes_erasure_keeps_tasks_and_blocks_late_segments(app, team):
    mid = team["meeting"]
    path = f"/meetings/{mid}/notes/clear"
    owner = login(app.test_client(), "admin_a")
    member = login(app.test_client(), "member_a")
    with app.app_context():
        meeting = db.session.get(Meeting, mid)
        meeting.intel_status = "ready"
        meeting.summary = meeting.transcript_full = "Budget"
        meeting.decisions = ["Proceed"]
        meeting.action_items = [{"text": "Plan", "task_id": team["task_a"]}]
        db.session.get(Task, team["task_a"]).source_meeting_id = mid
        db.session.add(TranscriptSegment(meeting_id=mid, user_id=team["member_a"],
                                         text="Budget", started_at=datetime.now()))
        db.session.commit()
    assert member.post(path, data={"confirm": "clear"}).status_code == 403
    assert owner.post(path).status_code == 400
    assert owner.post(path, data={"confirm": "clear"}).status_code == 302
    assert member.post(f"/api/meetings/{mid}/segment", json={"segments": []}).status_code == 409
    assert owner.post(f"/api/meetings/{mid}/finalize").status_code == 409
    with app.app_context():
        meeting = db.session.get(Meeting, mid)
        assert not meeting.summary and not meeting.transcript_full
        assert not meeting.action_items and not meeting.decisions
        assert TranscriptSegment.query.count() == 0
        assert Task.query.filter_by(source_meeting_id=mid).count() == 1


def test_reset_revokes_devices(app, team, monkeypatch):
    device = login(app.test_client(), "admin_a")
    sender = Mock(return_value="sent")
    monkeypatch.setattr("app.routes.auth.send_reset_email", sender)
    recovery = app.test_client()
    email = "admin_a@example.com"
    recovery.post("/auth/forgot-password", data={"email": email}).close()
    code = sender.call_args.args[1]
    data = {f"code{i}": digit for i, digit in enumerate(code, 1)}
    recovery.post("/auth/reset-password", data=dict(data, email=email, new_password="Secure123",
                                                      confirm_password="Secure123"))
    assert device.get("/auth/profile").status_code == 302
    with app.app_context():
        assert LoginSession.query.filter_by(user_id=team["admin_a"]).one().revoked


def test_csrf_and_device_failure(app, team, monkeypatch):
    client = login(app.test_client(), "member_a")
    app.config["WTF_CSRF_ENABLED"] = True
    for url in ("/auth/logout", "/api/realtime/auth", "/api/files/register"):
        assert client.post(url).status_code == 400
    assert client.get("/auth/profile").status_code == 200
    app.config["WTF_CSRF_ENABLED"] = False
    monkeypatch.setattr("app.security_utils.track_request", Mock(side_effect=RuntimeError()))
    assert client.get("/auth/profile").status_code == 503


def test_csv_cells_and_local_redirects(app, team):
    client = login(app.test_client(), "admin_a")
    with app.app_context():
        db.session.get(Task, team["personal_a"]).title = "  =123"
        db.session.commit()
    response = client.get("/export-csv")
    rows = list(csv.reader(StringIO(response.get_data(as_text=True))))
    assert any(row[0] == "'  =123" for row in rows)
    assert client.post("/notifications/read-all", headers={"Referer": "https://example.org/"}).location == "/"


def test_oauth_state_is_consumed_before_exchange(app, team, monkeypatch):
    client = login(app.test_client(), "admin_a")
    flow = Mock()
    monkeypatch.setattr("app.routes.google.Flow.from_client_config", flow)
    with client.session_transaction() as state:
        state["oauth_state"] = "issued"
    client.get("/google/callback?state=wrong")
    client.get("/google/callback?state=issued")
    flow.assert_not_called()

def test_invite_replacement_requires_admin(app, team):
    from app.models import Organization
    url = "/orgs/org-a/rotate-invite"
    for account in ("member_a", "outsider"):
        denied = login(app.test_client(), account)
        assert denied.post(url).status_code in (302, 403)
        with app.app_context():
            assert db.session.get(Organization, team["org_a"]).invite_code == "ORGA"
    admin = login(app.test_client(), "admin_a")
    assert admin.post(url).status_code == 302
    with app.app_context():
        code = db.session.get(Organization, team["org_a"]).invite_code
        assert code != "ORGA"
    newcomer = login(app.test_client(), "nobody")
    assert newcomer.post("/orgs/join", data={"invite_code": "ORGA"}).location == "/orgs/"
    assert newcomer.post("/orgs/join", data={"invite_code": code}).location == "/orgs/org-a"


def test_recovery_email_requires_password_and_proof(app, monkeypatch):
    from app.models import User
    from app.security_utils import SESSION_KEY
    from tests.factories import make_user
    import re

    with app.app_context():
        make_user("pilot")
        db.session.commit()
    send = Mock(return_value="sent")
    monkeypatch.setattr("app.routes.auth.send_via_brevo", send)
    primary = login(app.test_client(), "pilot")
    other = login(app.test_client(), "pilot")
    with primary.session_transaction() as state:
        original = state[SESSION_KEY]
    address = "new@example.com"
    primary.post("/auth/profile_update", data={"email": address})
    url = "/auth/change-email"
    form = dict(action="send", address=address, password="bad")
    primary.post(url, data=form)
    send.assert_not_called()
    form["password"] = "Passw0rd"
    primary.post(url, data=form)
    assert send.call_args.args[0] == address
    code = re.search(r"[0-9]{8}", send.call_args.args[2]).group()
    primary.post(url, data=dict(action="confirm", code="wrong"))
    with app.app_context():
        assert User.query.one().email == "pilot@example.com"
    primary.post(url, data=dict(action="confirm", code=code))
    with primary.session_transaction() as state:
        assert state[SESSION_KEY] != original
        assert "email_change" not in state
    with app.app_context():
        assert User.query.one().email == address
        assert LoginSession.query.filter_by(session_token=original).first() is None
    assert primary.get("/auth/profile").status_code == 200
    assert other.get("/auth/profile").status_code == 302


def test_failed_or_expired_email_change(app, team, monkeypatch):
    from app.models import User
    client = login(app.test_client(), "admin_a")
    send = Mock(return_value="failed")
    monkeypatch.setattr("app.routes.auth.send_via_brevo", send)
    url = "/auth/change-email"
    form = dict(action="send", address="new@example.com", password="Passw0rd")
    client.post(url, data=form)
    with client.session_transaction() as state:
        assert "email_change" not in state
    send.return_value = "sent"
    client.post(url, data=form)
    with client.session_transaction() as state:
        address, proof, _ = state["email_change"]
        state["email_change"] = [address, proof, 0]
    client.post(url, data=dict(action="confirm", code="00000000"))
    with client.session_transaction() as state:
        assert "email_change" not in state
    with app.app_context():
        assert db.session.get(User, team["admin_a"]).email == "admin_a@example.com"


def test_failed_profile_storage_keeps_picture(app, team, monkeypatch):
    from app.models import User
    from io import BytesIO

    monkeypatch.setenv("SUPABASE_URL", "https://storage.example.org")
    upload = Mock(return_value=None)
    monkeypatch.setattr("app.routes.auth._upload_to_supabase", upload)
    client = login(app.test_client(), "admin_a")
    with app.app_context():
        user = db.session.get(User, team["admin_a"])
        user.profile_picture = "previous.png"
        db.session.commit()
    for name in ("wrong.jpg", "new.png"):
        client.post("/auth/profile_update", data={
            "profile_picture": (BytesIO(b"\x89PNG\r\n\x1a\nsynthetic"), name)})
    upload.assert_called_once()
    with app.app_context():
        assert db.session.get(User, team["admin_a"]).profile_picture == "previous.png"
