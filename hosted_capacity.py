"""One bounded Render rehearsal. No endpoint accepts a test trigger."""
import json
import os
import re
import secrets
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

HOST = "hiveflow-dev1-staging.onrender.com"
SLUG = "phase6-capacity-dec17b"
SERVICE = "srv-dchd73c9v7es73bkk0hg"


def check(ok, label):
    if not ok:
        raise RuntimeError(label)


def target():
    from staging import verify
    verify(os.environ)
    check(os.environ.get("RENDER_SERVICE_ID") == SERVICE and
          os.environ.get("RENDER_EXTERNAL_HOSTNAME") == HOST and
          os.environ.get("SUMMARIZER_ENGINE") == "extractive", "target")


def report(*parts):
    print("HF6R2", *parts, flush=True)


def prepare(app):
    from app.extensions import db
    from app.models import Meeting, NotesJob, Organization, User
    from app.notes_worker import report_queue
    from tests.factories import make_org, make_project, make_task, add_member
    target()
    with app.app_context():
        if Organization.query.filter_by(slug=SLUG).first():
            report("already claimed")
            return
        password = secrets.token_urlsafe(32)
        users = [User(username=f"{SLUG}{n}", email=f"{SLUG}{n}@example.invalid",
                      email_verified=True) for n in range(50)]
        users[0].set_password(password)
        for user in users[1:]:
            user.password_hash = users[0].password_hash
        db.session.add_all(users)
        db.session.flush()
        org = make_org(SLUG, users[0], invite=secrets.token_hex(8))
        project = make_project(org, users[0])
        tasks = []
        for n, user in enumerate(users):
            if n:
                add_member(org, user, "Admin")
            tasks.append(make_task(user, project=project, title=f"Probe {n}").id)
        meeting = Meeting(org_id=org.id, created_by=users[0].id,
                          title="Synthetic capacity", scheduled_for=datetime.now(timezone.utc))
        db.session.add(meeting)
        db.session.flush()
        payload = dict(tasks=tasks, project=project.id, meeting=meeting.id, password=password)
        db.session.commit()
        # No worker can see this uncommitted synthetic alert fixture.
        try:
            db.session.add(NotesJob(id=secrets.token_hex(16), meeting_id=meeting.id,
                                    version="synthetic", actor=users[0].id, status="queued",
                                    available=time.time()+600, created=time.time()-181))
            db.session.flush()
            start = time.monotonic()
            metrics = report_queue()
            check(metrics["age_seconds"] >= 180, "alert")
        finally:
            db.session.rollback()
        check(not NotesJob.query.filter_by(meeting_id=payload["meeting"]).first(), "rollback")
        report("ALERT simulated age", metrics["age_seconds"], "detected_ms",
               round((time.monotonic()-start)*1000), "rolled_back")
    child = subprocess.Popen([sys.executable, "-u", "hosted_capacity.py"], stdin=subprocess.PIPE)
    child.stdin.write(json.dumps(payload).encode())
    child.stdin.close()


def send(client, path, status=200, **kw):
    check(path.startswith("/") and not path.startswith("//"), "path")
    response = client.request("POST" if kw else "GET", "https://" + HOST + path,
                              timeout=(5, 12), allow_redirects=False, **kw)
    check(response.status_code == status, f"{path.split('?')[0]} status {response.status_code}")
    return response


def token(response):
    match = re.search(rb'name="csrf_token" value="([^"]+)"', response.content)
    check(match, "missing csrf")
    return match[1].decode()


def login(n, password):
    client = requests.Session()
    client.trust_env = False
    client.auth = ("stage", os.environ["STAGING_PASSWORD"])
    client.headers["Referer"] = "https://" + HOST + "/"
    csrf = token(send(client, "/auth/login"))
    send(client, "/auth/login", 302, data=dict(email=f"{SLUG}{n}", password=password,
                                              csrf_token=csrf))
    client.headers["X-CSRFToken"] = token(send(client, "/orgs/"))
    return client


def audit(payload, expected, comments):
    import psycopg2
    conn = psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=6)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id,title FROM task WHERE project_id=%s", (payload["project"],))
            check(dict(cur.fetchall()) == expected, "edits")
            cur.execute("SELECT task_id, content FROM task_comment WHERE task_id=ANY(%s)",
                        (payload["tasks"],))
            check(sorted(cur.fetchall()) == sorted(comments), "comments")
            cur.execute("SELECT intel_status FROM meeting WHERE id=%s", (payload["meeting"],))
            check(cur.fetchone() == ("ready",), "notes")
    finally:
        conn.close()


def summary(label, values):
    values = sorted(values)
    report(label, "n", len(values), "p95_ms", round(statistics.quantiles(
        values, n=100, method="inclusive")[94]), "max_ms", round(values[-1]))


def run(payload):
    target()
    # Allow the new service to become live before creating authenticated sessions.
    report("preparing")
    time.sleep(60)
    clients = []
    expected = {tid: f"Probe {n}" for n, tid in enumerate(payload["tasks"])}
    comments = []
    for n in range(50):
        clients.append(login(n, payload["password"]))
        if (n+1) % 10 == 0:
            report("logins", n+1)
        time.sleep(6.2)
    base = "/api/meetings/" + str(payload["meeting"])
    segments = [dict(seq=n, text="We will write synthetic notes tomorrow. "*8) for n in range(80)]
    check(send(clients[0], base+"/segment", json=dict(segments=segments)).json()["stored"] == 80,
          "transcript")
    board = "/projects/" + str(payload["project"])
    dashboard = "/orgs/" + SLUG
    def interval(size, duration, pause):
        stop = threading.Event()
        deadline = time.monotonic()+duration
        samples = []
        report("begin", size, "pause", pause)
        if size == 25 and pause == 2:
            send(clients[0], base+"/finalize", 202, json={})

        def visit(n):
            tid = payload["tasks"][n]
            i = n
            stop.wait(n*pause/size)
            try:
                while time.monotonic() < deadline and not stop.is_set():
                    title = f"Probe {size}-{n}-{i}"
                    route, path, form = [
                        ("board", board, None),
                        ("edit", f"/edit/{tid}", dict(title=title, status="Pending")),
                        ("dashboard", dashboard, None),
                        ("search", dashboard+"/docs/search?q=release", None),
                        ("comment", f"/tasks/{tid}/comment", dict(content=title)),
                    ][i % 5]
                    start = time.monotonic()
                    if form:
                        send(clients[n], path, 302, data=form)
                    else:
                        send(clients[n], path)
                    ms = (time.monotonic()-start)*1000
                    samples.append((route, ms))
                    check(ms < 10000, "overload")
                    if route == "edit":
                        expected[tid] = title
                    if route == "comment":
                        comments.append((tid, title))
                    i += 1
                    stop.wait(pause)
            except Exception:
                stop.set()
                raise

        overloaded = False
        with ThreadPoolExecutor(max_workers=size) as executor:
            jobs = [executor.submit(visit, n) for n in range(size)]
            while not all(job.done() for job in jobs):
                if stop.wait(10):
                    break
                if time.monotonic() >= deadline:
                    break
                if len(samples) >= 100:
                    check_slow = sum(ms > 3000 for _, ms in samples[-100:])
                    if check_slow >= 20:
                        stop.set()
                        overloaded = True
                        break
                if int(deadline-time.monotonic()) % 60 >= 50:
                    report("progress", size, len(samples), "left", round(deadline-time.monotonic()))
            for job in jobs:
                job.result()
        audit(payload, expected, comments)
        for name in ("board", "edit", "dashboard", "search", "comment"):
            times = [v for key, v in samples if key == name]
            if len(times) > 1:
                summary(f"{size} pace{pause} {name}", times)
        report("verified", size, "requests", len(samples), "comments", len(comments))
        if overloaded:
            report("OVERLOAD", size, "pace", pause)
        return not overloaded

    if not (interval(25, 900, 2) and interval(50, 30, 2)):
        # Stop the busy workload. Only attempt a separate lower-rate profile
        # after one minute of quiet and successful integrity/readiness checks.
        time.sleep(60)
        check(send(clients[0], "/health/ready").json()["status"] == "ready", "readiness")
        check(interval(25, 900, 10) and interval(50, 30, 10), "lower rate overload")
    for client in clients:
        send(client, "/auth/logout", 302, data={"end": "1"})
        client.close()
    report("COMPLETE")


if __name__ == "__main__":
    try:
        run(json.load(sys.stdin))
    except Exception as exc:
        report("STOP", type(exc).__name__, str(exc)[:70] if type(exc) is RuntimeError else "")
        sys.exit(1)
