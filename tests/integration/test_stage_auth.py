from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from app.mailer import send_via_brevo
from app.models import User
from app.staging_auth import install, CALLBACK
from tests.integration.test_auth_flows import _register

EMAIL = "person@example.com"


def test_staging_auth(app, client, monkeypatch):
    install(app, {"STAGING_ALLOWED_EMAIL": EMAIL, "STAGING_GOOGLE_CLIENT_ID": "web",
                  "STAGING_GOOGLE_CLIENT_SECRET": "test"})
    monkeypatch.setenv("STAGING_ALLOWED_EMAIL", EMAIL)
    monkeypatch.setenv("BREVO_API_KEY", "test")
    monkeypatch.setenv("MAIL_SENDER", "sender@example.com")
    post = Mock(return_value=Mock(status_code=201))
    monkeypatch.setattr("requests.post", post)
    _register(client, "other@example.com")
    assert send_via_brevo("other@example.com", "test", "") == "unconfigured"
    post.assert_not_called()
    _register(client, EMAIL)
    with app.app_context():
        token = User.query.one().email_verify_token
    assert token in post.call_args.kwargs["json"]["htmlContent"]
    data = {"email": EMAIL, "password": "Passw0rd"}
    assert client.post("/auth/login", data=data).status_code == 200
    assert client.get("/auth/verify-email/" + token).location == "/auth/login"
    assert client.post("/auth/login", data=data).location != "/auth/login"
    with client.session_transaction() as state:
        assert state["_user_id"]
    client.post("/auth/logout")
    sender = Mock(return_value="sent")
    monkeypatch.setattr("app.routes.auth.send_reset_email", sender)
    client.post("/auth/forgot-password", data={"email": EMAIL}).close()
    form = {f"code{i}": digit for i, digit in enumerate(sender.call_args.args[1], 1)}
    form.update(email=EMAIL, new_password="NewPass123", confirm_password="NewPass123")
    assert client.post("/auth/reset-password", data=form).location == "/auth/login"
    assert "Sign in with Google" in client.get("/auth/login").text
    assert client.get("/auth/google/callback?state=wrong&code=a").status_code == 400
    post.return_value.json.return_value = {"id_token": "test-token"}
    verify = Mock()
    monkeypatch.setattr("app.staging_auth.id_token.verify_oauth2_token", verify)
    for email, verified, valid_nonce in [("outsider@example.com", True, True),
                                         (EMAIL, False, True), (EMAIL, True, False),
                                         (EMAIL, True, True)]:
        url = client.post("/auth/google").location
        fields = parse_qs(urlsplit(url).query)
        assert fields["redirect_uri"] == [CALLBACK] and fields["scope"] == ["openid email"]
        verify.return_value = {"sub": "123", "email": email, "email_verified": verified,
                               "nonce": fields["nonce"][0] if valid_nonce else "bad"}
        path = "/auth/google/callback?code=a&state=" + fields["state"][0]
        assert client.get(path).status_code == 302
        assert client.get(path).status_code == 400
        with client.session_transaction() as state:
            assert ("_user_id" in state) == (email == EMAIL and verified and valid_nonce)


def test_no_stage_google_in_production(client):
    assert client.post("/auth/google").status_code == 404
    assert "Sign in with Google" not in client.get("/auth/login").text
