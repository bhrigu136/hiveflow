from concurrent.futures import ThreadPoolExecutor

import pytest
from limits.storage import storage_from_string

from app.config import ProdConfig
from app.rate_storage import WorkerStorage
from app.output_safety import local_path


def test_hosted_production_requires_postgres(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("SECRET_KEY", "test-key")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        ProdConfig().validate()
    monkeypatch.setenv("DATABASE_URL", "postgres://localhost/test")
    ProdConfig().validate()
    monkeypatch.setenv("SECRET_KEY", "dev-secret-key-change-me")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        ProdConfig().validate()


def test_worker_counters_are_shared_and_expire(tmp_path, monkeypatch):
    uri = "worker-sqlite://" + str(tmp_path / "limits.db")
    workers = [storage_from_string(uri), WorkerStorage(uri)]
    assert all(worker.check() for worker in workers)
    monkeypatch.setattr("app.rate_storage.time.time", lambda: 100.0)
    with ThreadPoolExecutor(max_workers=4) as pool:
        hits = list(pool.map(lambda i: workers[i % 2].incr("login", 60), range(20)))
    assert sorted(hits) == list(range(1, 21))
    assert workers[0].get_expiry("login") == 160
    monkeypatch.setattr("app.rate_storage.time.time", lambda: 160.0)
    assert workers[1].get("login") == 0
    assert workers[0].incr("login", 60) == 1
    workers[1].clear("login")
    assert workers[0].get("login") == 0


def test_local_redirect_paths(app):
    with app.test_request_context("/"):
        assert local_path("/tasks?q=planning") == "/tasks?q=planning"
        assert local_path("http://localhost/home") == "/home"
        for value in ["//example.org", "/\\example.org", "https://example.org", "javascript:bad"]:
            assert local_path(value) is None


def test_request_log_redacts_token_and_query(app):
    import json
    import logging
    from app.logging_config import EventFormatter, RequestContextFilter
    with app.test_request_context("/auth/login?code=hidden"):
        record = logging.makeLogRecord(dict(msg="provider failed token=private-value"))
        RequestContextFilter().filter(record)
        output = EventFormatter().format(record)
        assert "private-value" not in output and "hidden" not in output
        assert json.loads(output)["endpoint"] == "auth.login"
