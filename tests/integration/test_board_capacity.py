"""Dashboard work must stay bounded as teams and discussions grow."""
from sqlalchemy import event

from app.extensions import db
from app.models import TaskComment, User
from tests.factories import (add_member, login, make_org, make_project, make_task,
                             make_user)


def test_dashboard_query_count_and_scoped_previews(app):
    with app.app_context():
        owner = make_user("owner")
        org = make_org("Alpha", owner)
        board = make_project(org, owner)
        task = make_task(owner, project=board)
        task.status = "Completed"
        tid, pid, oid, uid = task.id, board.id, org.id, owner.id
        other = make_user("other")
        foreign = make_task(other, project=make_project(make_org("Beta", other), other))
        foreign_id = foreign.id
        for key, message in [(tid, "Earlier note"), (tid, "Latest note"),
                             (foreign_id, "Unrelated private note")]:
            db.session.add(TaskComment(task_id=key, created_by=uid, content=message))
        db.session.commit()
        engine = db.engine

    client = login(app.test_client(), "owner")

    def dashboard():
        queries = []

        def record(conn, cursor, statement, *args):
            if statement.lstrip().upper().startswith("SELECT"):
                queries.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            response = client.get("/orgs/alpha")
            assert response.status_code == 200
            assert b"1 of 1 done" in response.data
            return len(queries), response.data
        finally:
            event.remove(engine, "before_cursor_execute", record)

    dashboard()
    initial, _ = dashboard()
    with app.app_context():
        from app.models import Organization
        org = db.session.get(Organization, oid)
        owner = db.session.get(User, uid)
        for i in range(5):
            make_project(org, owner, f"Empty {i}")
            add_member(org, make_user(f"newmember{i}"))
        db.session.commit()
    after, body = dashboard()
    assert b"newmember4" in body and b"0 of 0 done" in body
    assert after <= initial + 1
    url = f"/projects/{pid}"
    preview = client.get(url).data
    assert b"Latest note" in preview and b"Earlier note" not in preview
    assert b"Show all 2 comments" in preview
    full = client.get(f"{url}?thread={tid}").data
    assert full.index(b"Earlier note") < full.index(b"Latest note")
    assert b"Unrelated private note" not in client.get(f"{url}?thread={foreign_id}").data
    outsider = login(app.test_client(), "other")
    assert outsider.get(f"{url}?thread={tid}").status_code == 302
    assert outsider.get("/orgs/alpha").status_code == 302
    assert outsider.get("/orgs/absent-team").status_code == 404
    assert outsider.get("/projects/9999999").status_code == 404


def test_independent_board_pages_and_deep_links(app):
    with app.app_context():
        owner = make_user("paging")
        org = make_org("Page Org", owner)
        project = make_project(org, owner)
        for i in range(13):
            user = User(username=f"roster{i}", email=f"roster{i}@example.invalid",
                        password_hash=owner.password_hash)
            db.session.add(user)
            db.session.flush()
            add_member(org, user)
        old = make_task(owner, project=project, title="Oldest card")
        db.session.add(TaskComment(task_id=old.id, created_by=owner.id, content="Older thread"))
        for i in range(8):
            make_task(owner, project=project, title=f"Newer card {i}")
        make_task(owner, project=project, title="Active work").status = "Working"
        make_task(owner, project=project, title="Delivered work").status = "Completed"
        path, tid = f"/projects/{project.id}", old.id
        db.session.commit()
    client = login(app.test_client(), "paging")
    first = client.get(path).data
    assert b"Oldest card" not in first and b"Newer card 7" in first
    assert b"pending=2" in first and b"roster12" in first
    second = client.get(path+"?pending=2").data
    assert b"Oldest card" in second and b"Newer card 7" not in second
    assert b"Active work" in second and b"Delivered work" in second
    assert b"Older thread" in client.get(f"{path}?thread={tid}").data
    assert b"Newer card 7" in client.get(path+"?pending=bad&thread=99999999999999").data
    assert b"Oldest card" in client.get(path+"?pending=999").data
    assert b"roster12" not in client.get("/orgs/page-org").data
    assert b"roster12" in client.get("/orgs/page-org?members=2").data
