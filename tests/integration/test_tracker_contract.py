"""Public surface recorded from the Phase 4 tracker before splitting it."""

import ast
from datetime import date, timedelta
import inspect
import json
from pathlib import Path

from flask import url_for

from app.extensions import db
from app.tracker_models import GrowthPlan, DailyLog
from tests.factories import make_user, login


def contracts(app):
    routes = {}
    for rule in app.url_map.iter_rules():
        if not rule.endpoint.startswith("tracker."):
            continue
        view = inspect.unwrap(app.view_functions[rule.endpoint])
        calls = [n for n in ast.walk(ast.parse(inspect.getsource(view))) if isinstance(n, ast.Call)]
        fields = sorted(
            {
                ast.unparse(n.args[0])
                for n in calls
                if n.args and ast.unparse(n.func).startswith(("request.form.", "request.args."))
            }
        )
        templates = sorted(
            {n.args[0].value for n in calls if ast.unparse(n.func) == "render_template"}
        )
        responses = sorted(
            {
                ast.unparse(n.func)
                for n in calls
                if ast.unparse(n.func) in {"render_template", "jsonify", "redirect", "abort"}
            }
        )
        if any(ast.unparse(n.func) == "plan_record" for n in calls):
            responses = sorted(set(responses) | {"abort"})
        routes[rule.endpoint] = dict(
            path=rule.rule,
            methods=sorted(rule.methods - {"HEAD", "OPTIONS"}),
            templates=templates,
            fields=fields,
            responses=responses,
        )
    return routes


def test_contract_and_templates(app):
    expected = json.loads(Path(__file__).with_name("tracker_contract.json").read_text())
    assert contracts(app) == expected
    for route in expected.values():
        for name in route["templates"]:
            app.jinja_env.get_template(name)


def test_tracker_pages_and_ownership(app):
    with app.app_context():
        make_user("planner")
        make_user("stranger")
        db.session.commit()
    owner = login(app.test_client(), "planner")
    other = login(app.test_client(), "stranger")
    response = owner.post("/tracker/create", data={"name": "Leap", "template": "career_90day"})
    assert response.status_code == 302
    with app.app_context():
        plan = GrowthPlan.query.one()
        pid = plan.id
    with app.test_request_context():
        routes = [
            (
                rule,
                url_for(
                    rule.endpoint,
                    **{
                        arg: {"plan_id": pid, "category": "dsa"}.get(arg, 1)
                        for arg in rule.arguments
                    },
                ),
            )
            for rule in app.url_map.iter_rules()
            if rule.endpoint.startswith("tracker.")
        ]
    for rule, path in routes:
        if "GET" in rule.methods:
            assert owner.get(path, follow_redirects=True).status_code == 200, path
        if "plan_id" in rule.arguments:
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                assert other.open(path, method=method).status_code == 404, (method, path)
    with app.app_context():
        assert GrowthPlan.query.one().name == "Leap"
    assert owner.get(f"/tracker/{pid}/planner?date=2024-02-29").status_code == 200
    assert owner.get(f"/tracker/{pid}/planner?date=2026-01-01").status_code == 200
    assert owner.get(f"/tracker/{pid}/planner?date=bad").status_code == 200
    base = f"/tracker/{pid}/daily"
    assert owner.post(base + "/0/toggle").status_code == 400
    assert owner.post(base + "/2/toggle", data={"field": "dsa"}).status_code == 403
    result = owner.post(base + "/1/toggle", data={"field": "dsa"})
    assert result.status_code == 200 and result.json["value"] is True
    assert set(result.json) == {"ok", "field", "value", "completion_pct"}
    with app.app_context():
        assert DailyLog.query.one().date == date.today()
        GrowthPlan.query.one().start_date = date.today() + timedelta(days=1)
        db.session.commit()
    assert owner.post(base + "/1/toggle", data={"field": "dsa"}).status_code == 403


def test_child_record_must_belong_to_plan_and_category(app):
    from app.tracker_models import TopicEntry

    with app.app_context():
        make_user("learner")
        db.session.commit()
    client = login(app.test_client(), "learner")
    for name in ("Math", "Biology"):
        client.post("/tracker/create", data={"template": "career_90day", "name": name})
    with app.app_context():
        first, second = GrowthPlan.query.order_by(GrowthPlan.id).all()
        topic_id = TopicEntry.query.filter_by(plan_id=first.id, category="dsa").first().id
        paths = (f"/tracker/{first.id}/topics/sql", f"/tracker/{second.id}/topics/dsa")
    for path in paths:
        assert client.post(path, data={"action": "delete", "entry_id": topic_id}).status_code == 404
    with app.app_context():
        assert db.session.get(TopicEntry, topic_id) is not None
