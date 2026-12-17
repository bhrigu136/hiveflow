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
SLUG = "phase8-dec17f"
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
    with open(".bench8", "a") as stream:
        print(*parts, file=stream)
    print("HF8", *parts, flush=True)


def cpu():
    from pathlib import Path
    try:
        return {k: int(v) for k, v in (line.split() for line in
                Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())}
    except (OSError, ValueError):
        return {}


def queues(done, depth):
    port = f":{int(os.environ.get('PORT', 10000)):04X}"
    while not done.wait(2):
        try:
            with open("/proc/net/tcp") as stream:
                for row in stream:
                    fields = row.split()
                    if fields[1].endswith(port) and fields[3] == '0A':
                        depth.append(int(fields[4].split(':')[1], 16))
        except (OSError, ValueError, IndexError):
            return


def prepare(app):
    from app.extensions import db
    from app.models import Meeting, Organization, User
    from tests.factories import make_org, make_project, make_task, add_member
    target()
    with app.app_context():
        prior = Organization.query.filter_by(slug=SLUG).first()
        if prior:
            if prior.description and prior.description.startswith("preparing\n"):
                with open(".bench8", "w") as stream:
                    stream.write(prior.description)
            else:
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
    # OpenSSL looks up the issuer in the system trust directory on demand.
    # Keep a separate verified connection pool per user, as in the baseline.
    client.verify = "/etc/ssl/certs"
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
    import psycopg2
    with psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=6) as conn:
        with conn.cursor() as cur:
            cur.execute('UPDATE login_session SET revoked=true, revoked_at=NOW() '
                        'WHERE NOT revoked AND user_id IN (SELECT id FROM "user" '
                        'WHERE username=ANY(%s) AND email=username || %s)',
                        ([f"phase8-dec17d{n}" for n in range(50)], "@example.invalid"))
            report("previous cleanup", cur.rowcount)
    time.sleep(60)
    clients = []
    expected = {tid: f"Probe {n}" for n, tid in enumerate(payload["tasks"])}
    comments = []
    for n in range(50):
        clients.append(login(n, payload["password"]))
        if (n+1) % 10 == 0:
            report("logins", n+1)
        time.sleep(13)
    # Discard sockets idle during sign-in, preserving each user's cookie jar.
    for client in clients:
        client.get_adapter("https://" + HOST).close()
        send(client, "/health/live")
        time.sleep(0.4)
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
        ingress = []
        depths = []
        finished = threading.Event()
        before = cpu()
        client_cpu = time.process_time()
        threading.Thread(target=queues, args=(finished, depths), daemon=True).start()
        report("begin", size, "pause", pause)
        if size == 25 and pause == 2:
            send(clients[0], base+"/finalize", 202, json={})

        def visit(n):
            tid = payload["tasks"][n]
            i = n
            stop.wait(n*pause/size)
            try:
                while time.monotonic() < deadline and not stop.is_set():
                    title = f"Probe {size}-{pause}-{n}-{i}"
                    route, path, form = [
                        ("board", board, None),
                        ("edit", f"/edit/{tid}", dict(title=title, status="Pending")),
                        ("dashboard", dashboard, None),
                        ("search", dashboard+"/docs/search?q=release", None),
                        ("comment", f"/tasks/{tid}/comment", dict(content=title)),
                    ][i % 5]
                    start = time.monotonic()
                    if form:
                        reply = send(clients[n], path, 302, data=form)
                    else:
                        reply = send(clients[n], path)
                    ms = (time.monotonic()-start)*1000
                    ingress.append((float(reply.headers["X-Stage-Start"])-start)*1000)
                    samples.append((route, ms, float(reply.headers.get("X-Stage-Ms", -1))))
                    if ms >= 10000:
                        stop.set()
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
                    check_slow = sum(ms > 3000 for _, ms, _ in samples[-100:])
                    if check_slow >= 20:
                        stop.set()
                        overloaded = True
                        break
                if int(deadline-time.monotonic()) % 60 >= 50:
                    report("progress", size, len(samples), "left", round(deadline-time.monotonic()))
            for job in jobs:
                job.result()
        finished.set()
        after = cpu()
        report("cpu", size, {k: after[k]-before[k] for k in before.keys() & after.keys()},
               "client_s", round(time.process_time()-client_cpu, 2))
        report("accept_queue", size, len(depths), "nonzero", sum(x > 0 for x in depths),
               "peak", max(depths, default=-1))
        if len(ingress) > 1:
            summary("client_to_wsgi", ingress)
        audit(payload, expected, comments)
        for name in ("board", "edit", "dashboard", "search", "comment"):
            times = [v for key, v, _ in samples if key == name]
            if len(times) > 1:
                summary(f"{size} pace{pause} {name}", times)
                server = [v for key, _, v in samples if key == name]
                summary(f"{size} server{pause} {name}", server)
        report("verified", size, "requests", len(samples), "comments", len(comments))
        overloaded = overloaded or stop.is_set()
        if overloaded:
            report("OVERLOAD", size, "pace", pause)
        return not overloaded

    check(send(clients[0], "/health/ready").json()["status"] == "ready", "readiness")
    if interval(25, 900, 2):
        interval(50, 30, 2)
    for client in clients:
        send(client, "/auth/logout", 302, data={"end": "1"})
        client.close()
    report("COMPLETE")


if __name__ == "__main__":
    try:
        fixture = json.load(sys.stdin)
        try:
            run(fixture)
        finally:
            target()
            import psycopg2
            with psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=6) as conn:
                with conn.cursor() as cur:
                    names = [f"{SLUG}{n}" for n in range(50)]
                    cur.execute('UPDATE login_session SET revoked=true, revoked_at=NOW() '
                                'WHERE NOT revoked AND user_id IN (SELECT id FROM "user" '
                                'WHERE username=ANY(%s) AND email=username || %s)',
                                (names, "@example.invalid"))
                    count = cur.rowcount
            report("revoked remaining", count)
            with open(".bench8") as stream:
                result = stream.read()
            with psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=6) as conn:
                with conn.cursor() as cur:
                    cur.execute("UPDATE organization SET description=%s WHERE slug=%s "
                                "AND created_by=(SELECT id FROM \"user\" WHERE username=%s)",
                                (result, SLUG, SLUG+"0"))
    except Exception as exc:
        report("STOP", type(exc).__name__, type(exc.__context__).__name__)
        sys.exit(1)
