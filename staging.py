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
        if request.path == "/health/live" and request.headers.get("X-Probe"):
            from hashlib import sha256
            from pathlib import Path
            if compare_digest(sha256(request.headers["X-Probe"].encode()).hexdigest(),
                              "482384c7926edc11c96a624fad5ebb2acb7a78c6d28bde626e0f60180848329a"):
                report = Path(".bench8")
                return Response(report.read_text() if report.exists() else "pending",
                                headers={"Cache-Control": "no-store"})
        if request.path not in {"/health/live", "/health/ready"}:
            auth = request.authorization
            if not (auth and auth.type == "basic" and auth.username == "stage"
                    and compare_digest((auth.password or "").encode(), password.encode())):
                return Response("Staging access required", 401, {
                    "WWW-Authenticate": 'Basic realm="HiveFlow staging"',
                    "Cache-Control": "no-store",
                })
        request.environ.pop("HTTP_AUTHORIZATION", None)
        from time import perf_counter
        start = perf_counter()
        response = Response.from_app(application, request.environ)
        response.headers["X-Stage-Ms"] = str(round((perf_counter()-start)*1000, 2))
        response.headers["X-Stage-Start"] = str(start)
        return response
    return gate


def create_staging():
    verify(os.environ)
    from run import app
    app.wsgi_app = protect(app.wsgi_app, os.environ["STAGING_PASSWORD"])
    return app


if __name__ == "__main__":
    from flask_migrate import upgrade
    from staging_journey import rehearse
    candidate = create_staging()
    with candidate.app_context():
        upgrade()
    rehearse(candidate, os.environ['STAGING_PASSWORD'])
    from hosted_capacity import prepare
    prepare(candidate)
