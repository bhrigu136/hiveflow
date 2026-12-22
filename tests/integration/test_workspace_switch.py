from datetime import date

from app.extensions import db
from app.models import OrgMember
from tests.factories import add_member, login, make_org, make_project, make_task, make_user


def test_workspace_switch_and_revocation(app, client):
    assert client.get('/orgs/').status_code == 302
    with app.app_context():
        user = make_user('switcher')
        lead = make_user('teamlead')
        make_org('AlphaSpace', user)
        team = make_org('BetaSpace', lead)
        grant = add_member(team, user).id
        make_org('HiddenSpace', lead)
        project = make_project(team, lead)
        task = make_task(lead, project=project, assigned_to=user.id, title='TeamDeadline')
        task.deadline = date(2030, 1, 15)
        private = make_task(lead, title='OtherPrivate', assigned_to=user.id)
        private.deadline = task.deadline
        db.session.commit()

    login(client, 'switcher')
    response = client.get('/orgs/')
    assert response.cache_control.no_store
    assert 'AlphaSpace' in response.text and 'BetaSpace' in response.text
    assert 'HiddenSpace' not in response.text
    assert 'Admin' in response.text and 'Member' in response.text
    assert '/my-day' in response.text
    calendar = '/calendar?month=2030-01'
    assert 'TeamDeadline' in client.get(calendar).text
    assert 'OtherPrivate' not in client.get(calendar).text
    with app.app_context():
        db.session.delete(db.session.get(OrgMember, grant))
        db.session.commit()
    assert 'BetaSpace' not in client.get('/orgs/').text
    assert client.get('/orgs/betaspace').status_code == 302
    assert 'TeamDeadline' not in client.get(calendar).text



def test_assignment_access_stays_in_sync(app, client):
    from datetime import timedelta

    yesterday = date.today() - timedelta(days=1)
    with app.app_context():
        user = make_user('scopeuser')
        owner = make_user('scopeowner')
        team = make_org('ScopeTeam', owner)
        grant = add_member(team, user).id
        project = make_project(team, owner)
        for title in ('PendingShared', 'FinishedShared'):
            task = make_task(owner, project=project, assigned_to=user.id, title=title)
            task.deadline = yesterday
            if title == 'FinishedShared':
                task.status = 'Completed'
        make_task(user, title='KeepPersonal').deadline = yesterday
        db.session.commit()

    login(client, 'scopeuser')
    calendar = '/calendar?month=' + yesterday.strftime('%Y-%m')
    for url in (calendar, '/notifications/'):
        body = client.get(url).text
        assert 'KeepPersonal' in body and 'PendingShared' in body
    assert 'data-count="1"' in client.get('/auth/profile').text

    with app.app_context():
        db.session.delete(db.session.get(OrgMember, grant))
        db.session.commit()
    for url in (calendar, '/notifications/'):
        body = client.get(url).text
        assert 'KeepPersonal' in body and 'PendingShared' not in body
    profile = client.get('/auth/profile')
    assert profile.status_code == 200 and 'data-count="1"' not in profile.text
