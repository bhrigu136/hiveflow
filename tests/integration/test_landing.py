from app.extensions import db
from tests.factories import login, make_user


def test_public_demo_and_private_workspace(client):
    for path in ('/', '/demo'):
        response = client.get(path)
        assert response.status_code == 200
        assert b'Interactive demo' in response.data
        assert (b'Common questions' in response.data) == (path == '/')
    assert client.get('/tasks').status_code == 302


def test_member_root_preserves_dashboard(app, client):
    with app.app_context():
        make_user('visitor')
        db.session.commit()
    login(client, 'visitor')
    assert client.get('/').location.endswith('/home')
    assert client.get('/?status=all').status_code == 200
    assert b'My workspace' in client.get('/demo').data
