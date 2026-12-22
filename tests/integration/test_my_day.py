import pytest
from tests.factories import login, make_user, make_org, make_project, make_task
from app.extensions import db
from datetime import date

pytestmark = pytest.mark.integration


def test_private_day(app, client):
    assert client.get('/my-day').status_code == 302
    with app.app_context():
        me = make_user('dayowner')
        other = make_user('dayother')
        project = make_project(make_org('Day org', me), me)
        for owner, scope in [(me, project), (other, None)]:
            task = make_task(owner, project=scope, title='InvisibleFixture')
            task.deadline = date(2027, 1, 10)
        db.session.commit()
    login(client, 'dayowner')
    url = '/my-day?day=2027-01-10'
    for title in ['<script>unsafe</script>', 'Revision']:
        assert client.post('/my-day', data=dict(day='2027-01-10', title=title, time_slot='09:00')).status_code == 302
    response = client.get(url)
    assert response.cache_control.no_store
    assert b'InvisibleFixture' not in response.data
    assert b'&lt;script&gt;' in response.data
    assert b'Same start time' in response.data
    assert b'Revision' not in client.get('/my-day?day=2027-01-11').data
    assert client.get('/my-day?day=no').status_code == 400
    assert client.post('/my-day', data=dict(day='2027-01-10', title='X', time_slot='25:00')).status_code == 400


def test_day_csrf_and_owner(app, client):
    import re
    from app.models import Task
    with app.app_context():
        owner_id = make_user('daysecure').id
        stranger_id = make_user('stranger').id
        db.session.commit()
    login(client, 'daysecure')
    app.config['WTF_CSRF_ENABLED'] = True
    body = client.get('/my-day').data
    token = re.search(rb'name="csrf_token" value="([^"]+)"', body)[1].decode()
    data = dict(day='2027-01-01', title='Flexible example', user_id=stranger_id)
    assert client.post('/my-day', data=data).status_code == 400
    assert client.post('/my-day', data=dict(data, csrf_token=token)).status_code == 302
    with app.app_context():
        task = Task.query.filter_by(title='Flexible example').one()
        assert task.user_id == owner_id
        assert task.time_slot is None


def test_timeline_order_and_completion(app, client):
    from app.models import Task
    with app.app_context():
        make_user('timeline')
        db.session.commit()
    login(client, 'timeline')
    url = '/my-day?day=2027-01-10'
    for slot in ['17:00', '', '12:00', '00:00']:
        client.post('/my-day', data=dict(day='2027-01-10', title='Task ' + slot, time_slot=slot))
    page = client.get(url).text
    assert page.index('Morning &') < page.index('Afternoon &') < page.index('Evening &') < page.index('Flexible &')
    with app.app_context():
        task_id = Task.query.filter_by(title='Task 12:00').one().id
        from flask import url_for
        with app.test_request_context():
            action = url_for('tasks.mark_complete', task_id=task_id)
    assert client.post(action, data={'next': url}, follow_redirects=True).request.path == '/my-day'
    assert '1 of 4 complete' in client.get(url).text
    client.post(f'/toggle/{task_id}', data={'next': url})
    assert '0 of 4 complete' in client.get(url).text
