"""Render staging entry point only. Production continues to use run:app."""
import os
from hmac import compare_digest
from urllib.parse import urlsplit

from werkzeug.wrappers import Request, Response


def verify(env):
    url = urlsplit(env["DATABASE_URL"])
    if not (
        env.get("RENDER_GIT_BRANCH") == "dev-1"
        and env.get("PYTHON_DOTENV_DISABLED") == "1"
        and len(env.get("STAGING_PASSWORD", "")) >= 24
        and url.scheme in {"postgresql", "postgres"}
        and url.hostname and url.hostname.startswith("dpg-") and "." not in url.hostname
        and url.username == "hiveflow_stage" and url.path == "/hiveflow_dev1"
        and not url.query
    ):
        raise RuntimeError("Refusing unexpected staging configuration")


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


def create_staging():
    verify(os.environ)
    from run import app
    app.wsgi_app = protect(app.wsgi_app, os.environ["STAGING_PASSWORD"])
    return app


if __name__ == "__main__":
    from flask_migrate import upgrade
    from staging_journey import rehearse, rehearse_download
    candidate = create_staging()
    with candidate.app_context():
        upgrade()
        from app.attachment_audit import storage_report
        report = storage_report()
        print("Staging attachment audit:", report, flush=True)
        if report["status"] == "critical":
            raise RuntimeError("Check staging attachment integrity or capacity")
    rehearse(candidate, os.environ['STAGING_PASSWORD'])
    rehearse_download(candidate)
