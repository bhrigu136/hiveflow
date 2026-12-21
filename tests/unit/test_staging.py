import pytest
from werkzeug.test import Client
from werkzeug.wrappers import Request, Response

from staging import protect, verify


def test_staging_target():
    config = dict(RENDER_GIT_BRANCH="dev-1", PYTHON_DOTENV_DISABLED="1",
                  STAGING_PASSWORD="x" * 32,
                  DATABASE_URL="postgresql://hiveflow_stage@dpg-example-a/hiveflow_dev1")
    verify(config)
    for change in [
        dict(RENDER_GIT_BRANCH="main"), dict(STAGING_PASSWORD=""), dict(PYTHON_DOTENV_DISABLED=""),
        dict(DATABASE_URL=config["DATABASE_URL"].replace("dpg-example-a", "external.example.com")),
        dict(DATABASE_URL=config["DATABASE_URL"] + "?host=other"),
        dict(DATABASE_URL=config["DATABASE_URL"].replace("hiveflow_dev1", "production")),
    ]:
        with pytest.raises(RuntimeError):
            verify(config | change)


def test_staging_access(monkeypatch):
    @Request.application
    def echo(request):
        assert "Authorization" not in request.headers
        return Response(request.get_data())

    client = Client(protect(echo, "synthetic"))
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123456789" + "0" * 28)
    live = client.get("/health/live")
    assert live.headers["X-Staging-Revision"] == "abc123456789"
    assert live.headers["Cache-Control"] == "no-store"
    assert "X-Staging-Revision" not in client.get("/").headers
    assert client.get("/health/ready").status_code == 200
    for path in ["/", "/auth/login", "/health/ready/other"]:
        assert client.get(path).status_code == 401
        assert client.get(path, auth=("stage", "invalid")).status_code == 401
    assert client.post("/", data=b"body", auth=("stage", "synthetic")).data == b"body"


def test_staging_isolates_providers_before_app_import():
    from staging import isolate
    env = dict(RENDER_GIT_BRANCH="dev-1", PYTHON_DOTENV_DISABLED="1",
               STAGING_PASSWORD="s" * 32, SECRET_KEY="k" * 32,
               DATABASE_URL="postgresql://hiveflow_stage@dpg-example-a/hiveflow_dev1",
               SUMMARIZER_ENGINE="external", FLASK_ENV="development")
    providers = ("PUSHER_KEY", "GOOGLE_CLIENT_SECRET", "SUPABASE_KEY", "DATABASE_URL_LOCAL",
                 "BREVO_API_KEY", "MAIL_SENDER", "SENTRY_DSN", "GITHUB_APP_INSTALLATION_TOKEN")
    env.update(dict.fromkeys(providers, "unused"))
    wrong = env | {"RENDER_GIT_BRANCH": "main"}
    with pytest.raises(RuntimeError):
        isolate(wrong)
    assert wrong["PUSHER_KEY"] == "unused"
    isolate(env)
    assert not set(providers).intersection(env)
    assert env["FLASK_ENV"] == "production" and env["SUMMARIZER_ENGINE"] == "extractive"
    assert env["DATABASE_URL"].endswith("/hiveflow_dev1")
    assert env["SECRET_KEY"] == "k" * 32 and env["STAGING_PASSWORD"] == "s" * 32
    env.update(STAGING_ALLOWED_EMAIL=" Test@Example.com ", GOOGLE_CLIENT_ID="web",
               GOOGLE_CLIENT_SECRET="secret", MAIL_SENDER="sender", BREVO_API_KEY="test")
    isolate(env)
    assert env["STAGING_ALLOWED_EMAIL"] == "test@example.com"
    assert env["STAGING_GOOGLE_CLIENT_ID"] == "web"
    assert env["STAGING_GOOGLE_CLIENT_SECRET"] == "secret"
    assert "GOOGLE_CLIENT_ID" not in env and "GOOGLE_CLIENT_SECRET" not in env
    assert env["MAIL_SENDER"] == "sender" and env["BREVO_API_KEY"] == "test"
