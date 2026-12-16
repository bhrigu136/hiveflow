"""Authentication and account recovery regression tests."""
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from app.extensions import db
from app.models import User


def _register(client, email, password="Passw0rd", name="Test User"):
    return client.post("/auth/register", data={
        "name": name, "email": email,
        "password": password, "confirm_password": password,
    })


@pytest.mark.integration
class TestRegistration:
    def test_valid_registration_creates_user(self, app, client):
        _register(client, "new@example.com")
        with app.app_context():
            u = User.query.filter_by(email="new@example.com").first()
            assert u is not None
            assert u.email_verified is False  # verification required

    def test_password_never_stored_plaintext(self, app, client):
        _register(client, "pw@example.com", password="Secret123")
        with app.app_context():
            u = User.query.filter_by(email="pw@example.com").first()
            assert "Secret123" not in (u.password_hash or "")
            assert u.check_password("Secret123")

    def test_weak_password_rejected(self, app, client):
        _register(client, "weak@example.com", password="short")
        with app.app_context():
            assert User.query.filter_by(email="weak@example.com").first() is None

    def test_password_mismatch_rejected(self, app, client):
        client.post("/auth/register", data={
            "name": "X", "email": "mm@example.com",
            "password": "Passw0rd", "confirm_password": "Different1",
        })
        with app.app_context():
            assert User.query.filter_by(email="mm@example.com").first() is None


@pytest.mark.integration
class TestLogin:
    def _make_verified_user(self, app, email="v@example.com"):
        with app.app_context():
            u = User(username="v", email=email, email_verified=True)
            u.set_password("Passw0rd")
            db.session.add(u)
            db.session.commit()

    def test_correct_credentials_succeed(self, app, client):
        self._make_verified_user(app)
        r = client.post("/auth/login",
                        data={"email": "v@example.com", "password": "Passw0rd"})
        assert r.status_code == 302  # redirect on success

    def test_wrong_password_fails(self, app, client):
        self._make_verified_user(app)
        r = client.post("/auth/login",
                        data={"email": "v@example.com", "password": "wrong"})
        assert r.status_code == 200  # re-renders the form, no redirect

    def test_unverified_user_blocked(self, app, client):
        with app.app_context():
            u = User(username="uv", email="uv@example.com", email_verified=False)
            u.set_password("Passw0rd")
            db.session.add(u)
            db.session.commit()
        r = client.post("/auth/login",
                        data={"email": "uv@example.com", "password": "Passw0rd"})
        # unverified accounts are blocked at login: the form re-renders (200)
        # rather than redirecting. This confirms verification IS enforced —
        # correcting PROJECT_SPEC §W1 / SECURITY §3, which claim it is not.
        assert r.status_code == 200


@pytest.mark.integration
@pytest.mark.security
class TestAuthenticationRegressions:
    @pytest.mark.parametrize("delivery", ["sent", "failed", "unconfigured", "exception"])
    def test_forgot_password_does_not_leak_account_existence(self, app, monkeypatch, delivery):
        with app.app_context():
            db.session.add(User(username="known", email="known@example.com", password_hash="unused"))
            db.session.commit()
        sender = Mock(return_value=delivery)
        if delivery == "exception":
            sender.side_effect = TimeoutError()
        monkeypatch.setattr("app.routes.auth.send_reset_email", sender)
        monkeypatch.setattr("app.routes.auth.generate_otp", lambda: "642957")
        responses = []
        for email in ("known@example.com", "absent@example.com"):
            client = app.test_client()
            response = client.post("/auth/forgot-password", data={"email": email})
            responses.append((response.status_code, response.location, response.data))
            response.close()
            assert response.status_code == 302
            assert response.location == "/auth/reset-password"
            page = client.get(response.location)
            assert b"If an account exists" in page.data
            assert b"642957" not in page.data
            assert email.encode() in page.data
        assert responses[0] == responses[1]
        sender.assert_called_once_with("known@example.com", "642957", "known")

    def test_reset_code_is_single_use(self, app, client, monkeypatch):
        with app.app_context():
            db.session.add(User(username="known", email="known@example.com", password_hash="unused"))
            db.session.commit()
        sender = Mock(return_value="sent")
        monkeypatch.setattr("app.routes.auth.send_reset_email", sender)
        response = client.post("/auth/forgot-password", data={"email": " KNOWN@example.com "})
        response.close()
        code = sender.call_args.args[1]
        form = {f"code{i}": digit for i, digit in enumerate(code, 1)}
        form.update(email="known@example.com", new_password="NewPass123", confirm_password="NewPass123")
        assert client.post("/auth/reset-password", data=form).location == "/auth/login"
        form.update(new_password="OtherPass123", confirm_password="OtherPass123")
        assert client.post("/auth/reset-password", data=form).location == "/auth/reset-password"
        with app.app_context():
            user = User.query.one()
            assert user.check_password("NewPass123")
            assert user.reset_code is None and user.reset_code_expiry is None

    @pytest.mark.parametrize("expiry", [None, datetime.utcnow() - timedelta(minutes=1)])
    def test_missing_or_expired_deadline_rejects_code(self, app, client, expiry):
        with app.app_context():
            db.session.add(User(username="known", email="known@example.com", password_hash="unused",
                                reset_code="123456", reset_code_expiry=expiry))
            db.session.commit()
        form = {f"code{i}": str(i) for i in range(1, 7)}
        form.update(email="known@example.com", new_password="NewPass123", confirm_password="NewPass123")
        assert client.post("/auth/reset-password", data=form).location == "/auth/forgot-password"
        with app.app_context():
            assert User.query.one().password_hash == "unused"

    def test_session_rotated_on_login(self, app, client):
        with app.app_context():
            u = User(username="fx", email="fx@example.com", email_verified=True)
            u.set_password("Passw0rd")
            db.session.add(u)
            db.session.commit()

        with client.session_transaction() as sess:
            sess["login_session_token"] = "old-token"
            sess["planted"] = "attacker-fixed-value"

        client.post("/auth/login",
                    data={"email": "fx@example.com", "password": "Passw0rd"})

        with client.session_transaction() as sess:
            assert sess["_user_id"]
            assert sess["login_session_token"] != "old-token"
            assert "planted" not in sess

@pytest.mark.integration
@pytest.mark.security
def test_verification_resend_rotates_token_and_rejects_expiration(app, client, monkeypatch):
    mail = Mock(return_value="sent")
    monkeypatch.setattr("app.routes.auth.send_verification_email", mail)
    _register(client, "new@example.com")
    with app.app_context():
        user = User.query.one()
        old_token = user.email_verify_token
        user.email_verify_expiry = datetime.utcnow() - timedelta(minutes=1)
        db.session.commit()
    assert client.get(f"/auth/verify-email/{old_token}").location == "/auth/login"
    client.post("/auth/resend-verification", data={"email": "new@example.com"})
    with app.app_context():
        user = User.query.one()
        token = user.email_verify_token
        assert token and token != old_token and not user.email_verified
    assert mail.call_args.args[2].endswith(token)
    assert b"Invalid or expired" in client.get(f"/auth/verify-email/{old_token}", follow_redirects=True).data
    assert client.get(f"/auth/verify-email/{token}").location == "/auth/login"
    with app.app_context():
        user = User.query.one()
        assert user.email_verified and user.email_verify_token is None
    mail.reset_mock()
    for email in ("missing@example.com", "new@example.com"):
        client.post("/auth/resend-verification", data={"email": email})
    mail.assert_not_called()


@pytest.mark.integration
def test_profile_change_requires_password_and_survives_new_session(app, client):
    from tests.factories import make_user

    with app.app_context():
        make_user("author")
        db.session.commit()
    response = client.post("/auth/login?next=/auth/profile",
                           data={"email": "author", "password": "Passw0rd"})
    assert response.location == "/auth/profile"
    assert client.post("/auth/theme_update", json={"theme": "unknown"}).status_code == 400
    assert client.post("/auth/theme_update", json={"theme": "system"}).json["theme"] == "system"
    changes = dict(name="Updated", current_password="wrong", new_password="Changed123",
                   confirm_password="Changed123", theme="system")
    client.post("/auth/profile_update", data=changes)
    with app.app_context():
        user = User.query.one()
        assert user.check_password("Passw0rd") and user.name != "Updated"
    changes["current_password"] = "Passw0rd"
    client.post("/auth/profile_update", data=changes)
    assert client.get("/auth/logout").status_code == 405
    client.post("/auth/logout")
    assert client.get("/auth/profile").status_code == 302
    response = client.post("/auth/login?next=https://example.org/",
                           data={"email": "author", "password": "Changed123"})
    assert response.status_code == 302 and response.location.startswith("/")
    with app.app_context():
        user = User.query.one()
        assert user.name == "Updated" and user.theme_preference == "system"
