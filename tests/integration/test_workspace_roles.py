import re

from app.extensions import db
from tests.factories import add_member, login, make_org, make_user


def test_role_scope_and_invite_visibility(app, client, make_client):
    with app.app_context():
        owner = make_user('roleowner')
        member = make_user('roleuser')
        outsider = make_user('roleoutside')
        alpha = make_org('Alpha', owner, invite='AlphaPrivateCode')
        beta = make_org('Beta', owner, invite='BetaPrivateCode')
        add_member(alpha, member)
        add_member(beta, member)
        add_member(beta, outsider)
        owner_id, member_id, outsider_id = owner.id, member.id, outsider.id
        db.session.commit()
    actor = login(client, 'roleowner')
    user = login(make_client(), 'roleuser')
    app.config['WTF_CSRF_ENABLED'] = True

    def change(browser, target, role):
        page = browser.get('/orgs/alpha').text
        token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
        return browser.post(f'/orgs/alpha/members/{target}/role',
                            data={'csrf_token': token, 'role': role}).status_code

    assert 'AlphaPrivateCode' not in user.get('/orgs/alpha').text
    assert actor.post(f'/orgs/alpha/members/{member_id}/role', data={'role':'Admin'}).status_code == 400
    assert change(user, member_id, 'Admin') == 403
    assert change(actor, owner_id, 'Member') == 403
    assert change(actor, outsider_id, 'Admin') == 409
    assert change(actor, member_id, 'Owner') == 400
    assert change(actor, member_id, 'Admin') == 302
    assert change(actor, member_id, 'Admin') == 409
    assert change(user, member_id, 'Member') == 403
    page = user.get('/orgs/alpha')
    assert page.cache_control.no_store
    assert 'AlphaPrivateCode' in page.text
    assert 'BetaPrivateCode' not in user.get('/orgs/beta').text
    assert change(actor, member_id, 'Member') == 302
    assert 'AlphaPrivateCode' not in user.get('/orgs/alpha').text
