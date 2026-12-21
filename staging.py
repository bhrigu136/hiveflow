"""Render staging entry point only. Production continues to use run:app."""
import os
from hmac import compare_digest
from urllib.parse import urlsplit

from werkzeug.wrappers import Request, Response


def verify(env):
    url = urlsplit(env.get("DATABASE_URL", ""))
    if env.get("RENDER_GIT_BRANCH") != "dev-1" or env.get("PYTHON_DOTENV_DISABLED") != "1":
        raise RuntimeError("Refusing unexpected staging branch or dotenv setting")
    if len(env.get("STAGING_PASSWORD", "")) < 24:
        raise RuntimeError("Staging access password missing or too short")
    if not (
        url.scheme in {"postgresql", "postgres"}
        and url.hostname and url.hostname.startswith("dpg-") and "." not in url.hostname
        and url.username == "hiveflow_stage" and url.path == "/hiveflow_dev1"
        and not url.query
    ):
        raise RuntimeError("Refusing unexpected staging database target")


def protect(application, password):
    @Request.application
    def gate(request):
        if request.path not in {"/health/live", "/health/ready"}:
            auth = request.authorization
            if not (auth and auth.type == "basic" and auth.username == "stage"
                    and compare_digest((auth.password or "").encode(), password.encode())):
                return Response("Staging access required", 401, {
                    "WWW-Authenticate": 'Basic realm="HiveFlow staging"',
                    "Cache-Control": "no-store",
                })
        request.environ.pop("HTTP_AUTHORIZATION", None)
        response = Response.from_app(application, request.environ)
        if request.path == "/health/live" and os.getenv("RENDER_GIT_COMMIT"):
            response.headers["X-Staging-Revision"] = os.environ["RENDER_GIT_COMMIT"][:12]
            response.headers["Cache-Control"] = "no-store"
        return response
    return gate


def isolate(env):
    """Only the staging process drops provider credentials, before importing app modules."""
    verify(env)
    allowed = env.get("STAGING_ALLOWED_EMAIL", "").strip().lower()
    env["STAGING_ALLOWED_EMAIL"] = allowed
    # Only the sign-in handler can use these. Calendar stays disconnected.
    for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        if allowed and env.get(key):
            env["STAGING_" + key] = env[key]
    for key in list(env):
        if allowed and key in {"BREVO_API_KEY", "MAIL_SENDER"}:
            continue
        if key.startswith(("BREVO_", "MAIL_", "PUSHER_", "GOOGLE_", "SUPABASE_", "GITHUB_",
                           "SENTRY_", "GEMINI_", "OPENAI_")) or key == "DATABASE_URL_LOCAL":
            env.pop(key)
    env["SUMMARIZER_ENGINE"] = "extractive"
    env["FLASK_ENV"] = "production"


def create_staging():
    isolate(os.environ)
    from run import app
    from app.staging_auth import install
    install(app, os.environ)
    app.wsgi_app = protect(app.wsgi_app, os.environ["STAGING_PASSWORD"])
    return app


if __name__ == "__main__":
    from flask_migrate import upgrade
    candidate = create_staging()
    print("Staging auth configuration: email=%s google=%s" % (
        all(os.environ.get(k) for k in ("STAGING_ALLOWED_EMAIL", "BREVO_API_KEY", "MAIL_SENDER")),
        candidate.config["STAGING_GOOGLE_LOGIN"]), flush=True)
    from staging_journey import rehearse, rehearse_download
    with candidate.app_context():
        upgrade()
        from app.attachment_audit import storage_report
        report = storage_report()
        print("Staging attachment audit:", report, flush=True)
        if report["status"] == "critical":
            raise RuntimeError("Check staging attachment integrity or capacity")
    rehearse(candidate, os.environ['STAGING_PASSWORD'])
    rehearse_download(candidate)
