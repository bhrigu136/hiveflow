"""Installed by the isolated Render entry point only."""
import secrets
import time
from urllib.parse import urlencode

import requests
from flask import abort, flash, redirect, request, session, url_for
from flask_login import current_user, login_user, logout_user
from google.auth.transport.requests import Request
from google.oauth2 import id_token

from app.extensions import db, limiter
from app.models import User
from app.security_utils import record_login_session

HOST = "hiveflow-dev1-staging.onrender.com"
CALLBACK = f"https://{HOST}/auth/google/callback"


def install(app, env):
    allowed = env.get("STAGING_ALLOWED_EMAIL", "")
    client = env.get("STAGING_GOOGLE_CLIENT_ID")
    secret = env.get("STAGING_GOOGLE_CLIENT_SECRET")
    app.config["STAGING_GOOGLE_LOGIN"] = bool(allowed and client and secret)

    @app.before_request
    def restrict_staging():
        if request.blueprint != "auth":
            return
        if request.host != HOST and not (request.host == "localhost" and
                                        (app.testing or request.endpoint == "auth.login")):
            abort(400)
        if request.method == "POST" and request.endpoint in {
            "auth.register", "auth.forgot_password", "auth.resend_verification",
            "auth.login", "auth.change_email",
        }:
            email = request.form.get("email", "").strip().lower()
            if request.endpoint == "auth.login" and email in {
                "stage6admin", "stage6member", "stage6other"
            }:
                return
            if not allowed or email != allowed or request.endpoint == "auth.change_email":
                flash("Use the approved staging email address.", "warning")
                return redirect(url_for("auth.login"))

    if not app.config["STAGING_GOOGLE_LOGIN"]:
        return

    @app.post("/auth/google")
    @limiter.limit("10 per minute")
    def stage_google():
        if current_user.is_authenticated:
            return redirect(url_for("tasks.view_tasks"))
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        session["stage_oidc"] = [state, nonce, time.time()]
        return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": client, "redirect_uri": CALLBACK, "response_type": "code",
            "scope": "openid email", "state": state, "nonce": nonce,
            "prompt": "select_account",
        }))

    @app.get("/auth/google/callback")
    @limiter.limit("15 per minute")
    def stage_callback():
        pending = session.pop("stage_oidc", None)
        state = request.args.get("state", "")
        code = request.args.get("code")
        if (current_user.is_authenticated or not pending or not code or not state.isascii()
                or not secrets.compare_digest(pending[0], state)
                or not 0 <= time.time() - pending[2] <= 600):
            abort(400)
        try:
            result = requests.post("https://oauth2.googleapis.com/token", data={
                "client_id": client, "client_secret": secret, "code": code,
                "grant_type": "authorization_code", "redirect_uri": CALLBACK,
            }, timeout=10, allow_redirects=False)
            result.raise_for_status()
            claims = id_token.verify_oauth2_token(result.json()["id_token"], Request(), client)
            if (claims.get("nonce") != pending[1] or claims.get("email_verified") is not True
                    or claims.get("email", "").lower() != allowed or not claims.get("sub")):
                raise ValueError
        except Exception:
            flash("Google sign-in failed. Try again with the approved account.", "warning")
            return redirect(url_for("auth.login"))
        user = User.query.filter_by(email=allowed, email_verified=True).first()
        if not user:
            flash("Register and verify your staging email first.", "warning")
            return redirect(url_for("auth.login"))
        session.clear()
        if not login_user(user):
            abort(403)
        try:
            record_login_session(user)
        except Exception:
            db.session.rollback()
            logout_user()
            session.clear()
            abort(503)
        return redirect(url_for("tasks.view_tasks"))
