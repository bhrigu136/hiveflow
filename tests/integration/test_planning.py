from app.extensions import db
from tests.factories import make_org, make_user, make_task, make_project, login, add_member


def test_delivery_plan(app, client, make_client):
    with app.app_context():
        owner, colleague = make_user("lead"), make_user("developer")
        org = make_org("Design", owner)
        add_member(org, colleague)
        project = make_project(org, owner)
        url = f"/projects/{project.id}/plan"
        a = make_task(owner, project=project, title="Prototype").id
        b = make_task(owner, project=project, title="Demo", assigned_to=colleague.id).id
        other = make_task(owner, project=make_project(org, owner, "Elsewhere")).id
        db.session.commit()
    admin = login(client, "lead")
    member = login(make_client(), "developer")
    assert member.get(url).status_code == 200
    assert member.post(url, data={"action": "sprint"}).status_code == 403
    window = dict(action="sprint", starts="2026-01-02", due="2026-01-01", name="Launch")
    assert admin.post(url, data=window).status_code == 400
    window["due"] = "2026-01-10"
    assert admin.post(url, data=window).status_code == 302
    assert admin.post(url, data=dict(action="milestone", due="2026-01-10", name="Alpha")).status_code == 302
    plan = dict(action="task", task=b, points=3, sprint=1, milestone=2, requires=a)
    assert admin.post(url, data=plan).status_code == 302
    assert admin.get(url + "?sprint=999").status_code == 404
    view = admin.get(url + "?sprint=1&edit=" + str(b)).text
    assert "1 blocked" in view and "0 of 3" in view and "Alpha" in view
    assert admin.post(url, data=dict(plan, requires=other)).status_code == 404
    assert admin.post(url, data=dict(plan, task=a, requires=b)).status_code == 409
    assert admin.post(f"/toggle/{b}").status_code == 409
    assert admin.post(f"/complete/{a}").status_code == 302
    assert "25%" in admin.get(url).text
    assert admin.post(f"/toggle/{b}").status_code == 302
    assert admin.post(f"/toggle/{a}").status_code == 409
    assert admin.post(url, data=dict(action="remove", window=1)).status_code == 302
    assert "Demo" in admin.get(url).text
