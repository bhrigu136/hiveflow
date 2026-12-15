"""Meeting capture, recovery and task conversion on real migrations."""
from datetime import datetime
from unittest.mock import Mock

import pytest
from flask_migrate import upgrade

from app.extensions import db
from app.models import Meeting, Task, TranscriptSegment
from app.routes import meeting_intel
from tests.factories import login, two_org_world

pytestmark = pytest.mark.integration


@pytest.fixture
def room(migration_app, monkeypatch):
    with migration_app.app_context():
        upgrade()
        ids = two_org_world()
        meeting = Meeting(org_id=ids["org_a"], created_by=ids["admin_a"],
                          title="Check-in", scheduled_for=datetime(2026, 1, 1))
        db.session.add(meeting)
        db.session.commit()
        ids["meeting"] = meeting.id
    monkeypatch.setattr(meeting_intel, "broadcast_event", Mock())
    monkeypatch.setattr(meeting_intel, "broadcast_batch", Mock())
    engine = Mock()
    engine.name = "test"
    engine.summarize.return_value = {
        "summary": "Ready", "decisions": ["Ship"], "action_items": [{"text": "Publish notes"}],
    }
    monkeypatch.setattr(meeting_intel, "get_summarizer", lambda: engine)
    return ids, engine, login(migration_app.test_client(), "admin_a")


def test_meeting_to_task_and_retries(room, migration_app):
    ids, engine, owner = room
    mid = ids["meeting"]
    member = login(migration_app.test_client(), "member_a")
    outsider = login(migration_app.test_client(), "outsider")
    base = f"/api/meetings/{mid}"
    payload = {"segments": [{"seq": 1, "text": "Publish"}, {"seq": 2, "text": "notes"}]}
    assert outsider.post(base + "/segment", json=payload).status_code == 403
    assert member.post(base + "/segment", json={"segments": "bad"}).status_code == 400
    assert member.post(base + "/segment", json=payload).json["stored"] == 2
    assert member.post(base + "/segment", json=payload).json["stored"] == 0
    assert member.post(base + "/finalize").status_code == 403
    assert owner.post(base + "/finalize").json["status"] == "ready"
    assert "member_a: Publish notes" in engine.summarize.call_args.args[0]
    url = f"/meetings/{mid}/action-items/a0/convert"
    form = {"project_id": ids["project_a"], "assigned_to": ids["member_a"],
            "deadline": "2027-02-01"}
    assert member.post(url, json=form).status_code == 403
    for invalid in ({"project_id": 0}, {"project_id": "x"}, {"project_id": 999},
                    {"assigned_to": ids["outsider"]}, {"assigned_to": "x"}, {"title": " "}):
        assert owner.post(url, json={**form, **invalid}).status_code == 400
    assert owner.get(f"/meetings/{mid}/review").status_code == 200
    task_id = owner.post(url, json=form).json["task_id"]
    duplicate = owner.post(url, json=form)
    assert duplicate.status_code == 409 and duplicate.json["task_id"] == task_id
    assert member.get(f"/meetings/{mid}/notes").status_code == 200
    assert outsider.get(f"/meetings/{mid}/notes").status_code == 403
    assert owner.get("/meetings/notes").status_code == 200
    with migration_app.app_context():
        task = Task.query.filter_by(source_meeting_id=mid).one()
        assert (task.id, task.title, task.assigned_to) == (task_id, "Publish notes", ids["member_a"])
        assert db.session.get(Meeting, mid).action_items[0]["task_id"] == task_id


def test_empty_meeting_and_provider_failure(room, migration_app):
    ids, engine, owner = room
    mid = ids["meeting"]
    base = f"/api/meetings/{mid}"
    assert owner.post(base + "/finalize").json["empty"]
    engine.summarize.assert_not_called()
    owner.post(base + "/segment", json={"segments": [{"text": "Publish notes", "seq": 1}]})
    engine.summarize.side_effect = TimeoutError()
    assert owner.post(base + "/finalize").status_code == 500
    with migration_app.app_context():
        assert db.session.get(Meeting, mid).intel_status == "error"
        assert TranscriptSegment.query.one().text == "Publish notes"
    engine.summarize.side_effect = None
    assert owner.post(base + "/finalize").json["status"] == "ready"
