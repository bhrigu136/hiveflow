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
    assert b'Open teams' in client.get('/guide').data
    assert b'Team guide' in client.get('/home').data


def test_client_pages(client):
    for path, label in [('/guide', b'Create an account'), ('/pricing', b'Request a quote'),
                        ('/contact', b'Product feedback')]:
        response = client.get(path)
        assert response.status_code == 200
        assert label in response.data
        assert b'href="/demo"' in response.data
    assert b'mailto:' in client.get('/contact').data


def test_sales_examples(client):
    from scripts.export_pitch import render_pitch

    assert b'href="/examples"' in client.get('/').data
    online = client.get('/examples')
    assert online.status_code == 200
    assert b'href="/contact"' in online.data
    offline = render_pitch()
    assert 'href="mailto:' in offline
    assert '/static/' not in offline
    assert 'https://' not in offline
    for html in (online.get_data(as_text=True), offline):
        assert html.count('data-scenario=') == 3
        assert 'fictional project' in html
        assert 'Proposed pilot' in html
