"""Setup reflects only the signed-in user's activity, regardless of filters."""

from app.extensions import db
from tests.factories import login, make_org, make_task, make_user


def test_setup_and_invitation(app):
    with app.app_context():
        owner = make_user("owner")
        make_task(owner)
        make_org("Alpha", owner, invite="Secret_X8")
        make_user("newbie")
        db.session.commit()

    client = login(app.test_client(), "newbie")
    for path in ("/home", "/tasks"):
        body = client.get(path).data
        assert b"Welcome to HiveFlow" in body and b"0 of 3" in body
        assert b"Secret_X8" not in body
    assert b"Secret_X8" not in client.get("/orgs/alpha", follow_redirects=True).data
    error = client.post("/orgs/join", data={"invite_code": "secret_x8"}, follow_redirects=True)
    assert b"Check capitalization" in error.data and b'role="alert"' in error.data
    assert client.post("/add", data={"title": "Draft outline"}).status_code == 302
    assert b"1 of 3" in client.get("/tasks?q=unrelated").data
    joined = client.post("/orgs/join", data={"invite_code": " Secret_X8 "}, follow_redirects=True)
    assert b"Copy invitation" in joined.data
    assert b"2 of 3" in client.get("/home").data
