"""Opt-in synthetic rehearsal. Use pytest tests/capacity.py -s with local PostgreSQL."""
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from statistics import quantiles

import pytest
import sqlalchemy as sa
from flask_migrate import upgrade

from app import extensions
from app.extensions import db
from app.models import Meeting, Task, TaskComment, User, Project
from app.notes_worker import run_one
from tests.factories import login, make_task, two_org_world


@pytest.mark.skipif(sa.engine.make_url(os.getenv("MIGRATION_TEST_POSTGRES_URL", "sqlite://")).host
                    != "127.0.0.1", reason="Local fixture only")
@pytest.mark.integration
def test_capacity(migration_app, monkeypatch):
    app = migration_app
    url = sa.engine.make_url(app.config["SQLALCHEMY_DATABASE_URI"])
    if url.get_backend_name() != "postgresql":
        pytest.skip("Requires disposable PostgreSQL")
    assert url.host == "127.0.0.1" and "search_path=migration_" in url.query["options"]
    monkeypatch.setattr(extensions, "get_pusher", lambda: None)
    monkeypatch.setenv("SUMMARIZER_ENGINE", "extractive")
    with app.app_context():
        upgrade()
        ids = two_org_world()
        project = ids["project_a"]
        tasks = [make_task(db.session.get(User, ids["admin_a"]), project=db.session.get(Project, project)).id for _ in range(50)]
        meeting = Meeting(org_id=ids["org_a"], created_by=ids["admin_a"],
                          title="Capacity", scheduled_for=datetime.now())
        db.session.add(meeting)
        db.session.commit()
        mid = meeting.id
    clients = [login(app.test_client(), "admin_a") for _ in tasks]
    base = f"/api/meetings/{mid}"
    segments = [{"seq": i, "text": "We will publish release notes tomorrow. " * 8}
                for i in range(80)]
    assert clients[0].post(base + "/segment", json={"segments": segments}).json["stored"] == 80
    assert clients[0].post(base + "/finalize").status_code == 202

    def summarize():
        with app.app_context():
            assert run_one()

    comments = 0
    expected = {}
    for users, seconds in [(25, int(os.getenv("WARM_SECONDS", "900"))), (50, 30)]:
        deadline = time.monotonic() + seconds

        def traffic(index):
            client, tid = clients[index], tasks[index]
            samples = []
            iteration = index
            while time.monotonic() < deadline:
                title = f"Edit {users}-{index}-{iteration}"
                route, path, data = [
                    ("board", f"/projects/{project}", None),
                    ("edit", f"/edit/{tid}", {"title": title, "status": "Pending"}),
                    ("dashboard", "/orgs/org-a", None),
                    ("search", "/orgs/org-a/docs/search?q=release", None),
                    ("comment", f"/tasks/{tid}/comment", {"content": title})
                ][iteration % 5]
                start = time.monotonic()
                response = client.post(path, data=data) if data else client.get(path)
                elapsed = (time.monotonic() - start) * 1000
                assert response.status_code == (302 if data else 200), (route, response.status_code)
                samples.append((route, elapsed))
                if route == "edit":
                    expected[tid] = title
                iteration += 1
                time.sleep(2)
            return samples

        with ThreadPoolExecutor(max_workers=users + 1) as pool:
            if users == 25:
                summary = pool.submit(summarize)
            results = [x for group in pool.map(traffic, range(users)) for x in group]
            summary.result()
        for name in sorted(set(x[0] for x in results)):
            times = [ms for route, ms in results if route == name]
            print(users, name, len(times), "p95_ms", round(quantiles(times, n=100)[94], 1), flush=True)
        comments += sum(route == "comment" for route, _ in results)
        with app.app_context():
            assert TaskComment.query.count() == comments
            assert db.session.get(Meeting, mid).intel_status == "ready"
            assert all(db.session.get(Task, tid).title == title for tid, title in expected.items())
