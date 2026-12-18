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
