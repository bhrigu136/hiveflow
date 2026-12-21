"""One persistent synthetic journey for the isolated dev-1 database."""
import re
import secrets

from app.extensions import db
from app.models import Organization, Project, Task, TaskComment, User

SLUG = "stage-rehearsal-6"


def require(condition, step):
    if not condition:
        raise RuntimeError(f"Staging rehearsal failed at {step}")


def inspect_marker():
    org = Organization.query.filter_by(slug=SLUG).one()
    project = Project.query.filter_by(org_id=org.id).one()
    task = Task.query.filter_by(project_id=project.id).one()
    member = User.query.filter_by(username="stage6member").one()
    comment = TaskComment.query.filter_by(task_id=task.id).one()
    require(task.title == "Release marker" and task.assigned_to == member.id
            and task.status == "Completed" and comment.content == "Checked"
            and comment.created_by == member.id, "persistence")


def rehearse(app, password):
    with app.app_context():
        if Organization.query.filter_by(slug=SLUG).first():
            inspect_marker()
            print("Staging marker verified after restart", flush=True)
            return
        require(User.query.first() is None, "empty staging database")
        credentials = {}
        for name in ("stage6admin", "stage6member", "stage6other"):
            user = User(username=name, email=name + "@example.com", email_verified=True)
            credentials[name] = secrets.token_urlsafe(32)
            user.set_password(credentials[name])
            db.session.add(user)
        db.session.commit()
        member_id = User.query.filter_by(username="stage6member").one().id

    options = dict(base_url="https://localhost", auth=("stage", password),
                   headers={"Referer": "https://localhost/"})

    def token(response):
        match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
        require(response.status_code == 200 and match, "csrf form")
        return match[1].decode()

    def login(name):
        client = app.test_client()
        csrf = token(client.get("/auth/login", **options))

        def submit(path, **data):
            result = client.post(path, data=dict(data, csrf_token=csrf), **options)
            require(result.status_code == 302, path)
            return result.location

        submit("/auth/login", email=name, password=credentials[name])
        csrf = token(client.get("/orgs/", **options))
        return client, submit

    admin, owner = login("stage6admin")
    member, joiner = login("stage6member")
    outside, stranger = login("stage6other")
    require(owner("/orgs/create", name="Stage Rehearsal 6") == "/orgs/" + SLUG, "organization")
    with app.app_context():
        org = Organization.query.filter_by(slug=SLUG).one()
        code, oid = org.invite_code, org.id
    joiner("/orgs/join", invite_code=code)
    owner(f"/projects/{SLUG}/create", name="Release checks")
    with app.app_context():
        pid = Project.query.filter_by(org_id=oid).one().id
    board = f"/projects/{pid}"
    owner(board + "/task/add", title="Release marker", assigned_to=member_id)
    with app.app_context():
        tid = Task.query.filter_by(project_id=pid).one().id
    require(member.get(board, **options).status_code == 200, "member access")
    denied = outside.get(board, **options)
    require(denied.status_code in {302, 403, 404} and b"Release marker" not in denied.data,
            "outside access")
    joiner(f"/tasks/{tid}/comment", content="Checked")
    for _ in range(2):
        joiner(f"/toggle/{tid}")
    for client, submit in ((admin, owner), (member, joiner), (outside, stranger)):
        submit("/auth/logout")
        require(client.get("/auth/profile", **options).status_code == 302, "logout")
    with app.app_context():
        inspect_marker()
    print("Staging synthetic team journey passed", flush=True)


def rehearse_download(app):
    """Exercise the download view and its authorization on a rolled-back marker."""
    from flask_login import login_user
    from werkzeug.exceptions import Forbidden, Unauthorized
    from app.models import FileAttachment, PrivateAttachment
    from app.routes.files import download

    with app.app_context():
        inspect_marker()
        org = Organization.query.filter_by(slug=SLUG).one()
        project = Project.query.filter_by(org_id=org.id).one()
        member = User.query.filter_by(username="stage6member").one()
        outsider = User.query.filter_by(username="stage6other").one()
        token = secrets.token_hex(24)
        data = b"HiveFlow staging probe"
        path = "/api/files/" + token
        try:
            marker = FileAttachment(filename="probe.txt", file_url=path, file_size=len(data),
                                    uploaded_by=member.id, project_id=project.id)
            db.session.add(marker)
            db.session.flush()
            db.session.add(PrivateAttachment(token=token, attachment_id=marker.id, payload=data))
            db.session.flush()
            with app.test_request_context(path):
                try:
                    denied = download(token)
                except Unauthorized:
                    pass
                else:
                    require(denied.status_code in (302, 401), "anonymous download")
                require(login_user(member), "member session")
                response = download(token)
                response.direct_passthrough = False
                require(response.status_code == 200 and response.get_data() == data
                        and response.cache_control.no_store and response.cache_control.private
                        and response.headers["Content-Disposition"].startswith("attachment"),
                        "member download")
                require(login_user(outsider), "outsider session")
                try:
                    download(token)
                except Forbidden:
                    pass
                else:
                    raise RuntimeError("Staging rehearsal failed at outsider download")
        finally:
            db.session.rollback()
        require(db.session.get(PrivateAttachment, token) is None
                and FileAttachment.query.filter_by(file_url=path).first() is None, "probe rollback")
    print("Staging private download checks passed and rolled back", flush=True)
